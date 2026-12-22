# -*- coding: utf-8 -*-
"""Мнемокод — серверное ядро: SQLite (пользователи, подписки, рефералка,
состояние мини-аппа), рейтинг, данные для напоминаний.

База — один файл (по умолчанию mnemo.db рядом с проектом; путь переопределяется
переменной окружения MNEMO_DB). Таблица users совместима с bot-MVP: существующая
mnemo.db от старого бота подхватится, подписки пользователей сохранятся.
"""
import json
import os
import secrets
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DB = Path(os.getenv("MNEMO_DB") or Path(__file__).resolve().parent.parent / "mnemo.db")

REF_DISCOUNT = 0.10  # скидка 10% по реферальной ссылке — и приглашённому, и пригласившему

NEW_COLS = (
    ("first_name", "TEXT"),
    ("ref_by", "TEXT"),
    ("ref_code", "TEXT"),
    ("ref_bonus", "INTEGER DEFAULT 0"),
    ("xp", "INTEGER DEFAULT 0"),
    ("streak", "INTEGER DEFAULT 0"),
    ("last_active", "TEXT"),
    ("state_json", "TEXT"),
)


def ensure_db():
    con = _con()
    con.execute(
        """CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            username TEXT, created TEXT, sub_until TEXT)"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS reminders(
            user_id INTEGER, kind TEXT, sent_on TEXT,
            PRIMARY KEY(user_id, kind))"""
    )
    for col, decl in NEW_COLS:
        try:
            con.execute(f"ALTER TABLE users ADD COLUMN {col} {decl}")
        except sqlite3.OperationalError:
            pass  # колонка уже существует
    con.commit()
    con.close()


def _con():
    return sqlite3.connect(DB, timeout=15)


def demo_unlock() -> bool:
    return os.getenv("DEMO_UNLOCK", "").strip().lower() in ("1", "true", "yes")


# ── пользователи и подписка ──
def ensure_user(uid, first_name="", username=""):
    with _con() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id, username, created) VALUES(?,?,?)",
            (uid, username or "", date.today().isoformat()),
        )
        con.execute(
            "UPDATE users SET first_name=?, username=? WHERE user_id=?",
            (first_name or "", username or "", uid),
        )


def sub_until(uid):
    with _con() as con:
        row = con.execute("SELECT sub_until FROM users WHERE user_id=?", (uid,)).fetchone()
    return row[0] if row and row[0] else None


def is_subscribed(uid):
    if demo_unlock():
        return True
    until = sub_until(uid)
    if not until:
        return False
    return date.fromisoformat(until) >= date.today()


def extend_sub(uid, days):
    """Продление: дни прибавляются к текущей дате или к дате окончания подписки,
    если она ещё не истекла (раннее продление)."""
    with _con() as con:
        row = con.execute("SELECT sub_until FROM users WHERE user_id=?", (uid,)).fetchone()
        today = date.today()
        start = max(today, date.fromisoformat(row[0])) if row and row[0] else today
        until = start + timedelta(days=days)
        con.execute("UPDATE users SET sub_until=? WHERE user_id=?", (until.isoformat(), uid))
    return until


# ── состояние мини-аппа (прогресс синхронизируется с клиента) ──
def get_state(uid):
    with _con() as con:
        row = con.execute("SELECT state_json FROM users WHERE user_id=?", (uid,)).fetchone()
    if not row or not row[0]:
        return None
    try:
        return json.loads(row[0])
    except json.JSONDecodeError:
        return None


def save_state(uid, state):
    """Состояние уже очищено clean_state(); колонки xp/streak/last_active дублируются
    для рейтинга и воскресного отчёта."""
    payload = json.dumps(state, ensure_ascii=False)
    with _con() as con:
        con.execute(
            """UPDATE users SET state_json=?, xp=?, streak=?, last_active=?
               WHERE user_id=?""",
            (payload, state.get("xp", 0), state.get("streak", 0),
             state.get("last_active") or date.today().isoformat(), uid),
        )


def _as_int(v, lo, hi):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, v))


def _clean_reps(reps):
    if not isinstance(reps, dict):
        return {}
    out = {}
    for k, r in list(reps.items())[:600]:
        if not isinstance(k, str) or len(k) > 80 or not isinstance(r, dict):
            continue
        item = {}
        for field, limit in (("label", 120), ("due", 10), ("mode", 16), ("myq", 120), ("mya", 10)):
            v = r.get(field)
            if isinstance(v, str):
                item[field] = v[:limit]
        n = _as_int(r.get("n", 0), 0, 100)
        if n is not None:
            item["n"] = n
        if item.get("due") or item.get("myq"):
            out[k] = item
    return out


def clean_state(raw):
    """Белизна и пределы: клиент присылает состояние, сервер не доверяет лишнему."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, lo, hi in (("xp", 0, 10_000_000), ("streak", 0, 9999), ("trialBest", 0, 100)):
        if key in raw:
            v = _as_int(raw[key], lo, hi)
            if v is not None:
                out[key] = v
    if isinstance(raw.get("subsEver"), bool):
        out["subsEver"] = raw["subsEver"]
    if isinstance(raw.get("last_active"), str):
        out["last_active"] = raw["last_active"][:10]
    done = [x for x in raw.get("done", [])[:100] if isinstance(x, int) and 1 <= x <= 999]
    out["done"] = done
    ach = [a for a in raw.get("ach", [])[:100] if isinstance(a, str)][:100]
    out["ach"] = [a[:24] for a in ach]
    out["reps"] = _clean_reps(raw.get("reps"))
    fails = {}
    for k, v in list(raw.get("fails", {}).items())[:600]:
        if isinstance(k, str) and len(k) <= 80:
            n = _as_int(v, 0, 9999)
            if n:
                fails[k] = n
    out["fails"] = fails
    mstats = {}
    for m, ms in list(raw.get("mstats", {}).items())[:20]:
        if isinstance(m, str) and len(m) <= 16 and isinstance(ms, dict):
            mstats[m] = {"a": _as_int(ms.get("a", 0), 0, 1_000_000) or 0,
                         "ok": _as_int(ms.get("ok", 0), 0, 1_000_000) or 0}
    out["mstats"] = mstats
    if isinstance(raw.get("flags"), dict):
        out["flags"] = {str(k)[:24]: v for k, v in list(raw["flags"].items())[:50]
                        if isinstance(v, (int, str, bool))}
    pal = []
    for p in list(raw.get("palaces", []))[:10]:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name", ""))[:40].strip()
        pts = [str(x)[:40].strip() for x in list(p.get("pts", []))[:10]
               if isinstance(x, str) and str(x).strip()]
        if name and pts:
            pal.append({"name": name, "pts": pts})
    out["palaces"] = pal
    daily = raw.get("daily")
    if isinstance(daily, dict):
        out["daily"] = {str(k)[:16]: v for k, v in daily.items() if isinstance(v, (int, str, list))}
    return out


def stats_from_state(state):
    """(всего элементов, закреплено 4+, пора повторить) — для напоминаний и отчёта."""
    reps = (state or {}).get("reps", {})
    today = date.today().isoformat()
    total = len(reps)
    mastered = sum(1 for r in reps.values() if r.get("n", 0) >= 4)
    due = sum(1 for r in reps.values() if (r.get("due") or "9999-99-99") <= today)
    return total, mastered, due


# ── рефералка (логика из bot-MVP сохранена) ──
def get_ref_code(uid):
    with _con() as con:
        row = con.execute("SELECT ref_code FROM users WHERE user_id=?", (uid,)).fetchone()
    if row and row[0]:
        return row[0]
    code = secrets.token_hex(3).upper()  # 6 символов, например 7F2A9C
    with _con() as con:
        con.execute("UPDATE users SET ref_code=? WHERE user_id=? AND ref_code IS NULL", (code, uid))
    return code


def set_ref_by(uid, code):
    """Код пригласившего пишется один раз — первый переход по ссылке выигрывает."""
    with _con() as con:
        row = con.execute("SELECT ref_by, ref_code FROM users WHERE user_id=?", (uid,)).fetchone()
        if row and row[0]:
            return  # уже есть пригласивший
        if row and row[1] == code:
            return  # свой код
        con.execute("UPDATE users SET ref_by=? WHERE user_id=?", (code, uid))


def has_ref_discount(uid):
    with _con() as con:
        row = con.execute("SELECT ref_by, ref_bonus FROM users WHERE user_id=?", (uid,)).fetchone()
    return bool(row and (row[0] or row[1]))


def grant_ref_bonus(uid):
    """Приглашённый оплатил — пригласивший получает свою скидку 10% на продление."""
    with _con() as con:
        row = con.execute("SELECT ref_by FROM users WHERE user_id=?", (uid,)).fetchone()
        if not row or not row[0]:
            return None
        inv = con.execute("SELECT user_id FROM users WHERE ref_code=?", (row[0],)).fetchone()
        if inv:
            con.execute("UPDATE users SET ref_bonus=1 WHERE user_id=?", (inv[0],))
    return row[0]


def clear_ref_discount(uid):
    """Реферальная скидка разовая — списывается после успешной оплаты."""
    with _con() as con:
        con.execute("UPDATE users SET ref_by=NULL, ref_bonus=0 WHERE user_id=?", (uid,))


def discounted_price(uid, base):
    return round(base * (1 - REF_DISCOUNT)) if has_ref_discount(uid) else base


# ── рейтинг (по XP, синхронизируемому с мини-аппа) ──
def leaderboard(limit=10, days=None, me=None):
    q = ("SELECT user_id, COALESCE(NULLIF(first_name,''), NULLIF(username,''), 'Участник'), xp "
         "FROM users WHERE xp>0")
    args = []
    if days:
        q += " AND last_active>=?"
        args.append((date.today() - timedelta(days=days - 1)).isoformat())
    q += " ORDER BY xp DESC LIMIT ?"
    args.append(limit)
    with _con() as con:
        rows = con.execute(q, args).fetchall()
    out = []
    for uid, name, xp in rows:
        row = {"name": name[:24], "xp": xp}
        if uid == me:
            row["me"] = True
        out.append(row)
    return out


def rank_of(uid):
    with _con() as con:
        row = con.execute("SELECT xp FROM users WHERE user_id=?", (uid,)).fetchone()
        my = row[0] if row else 0
        total = con.execute("SELECT COUNT(*) FROM users WHERE xp>0").fetchone()[0]
        better = con.execute("SELECT COUNT(*) FROM users WHERE xp>?", (my,)).fetchone()[0]
    return better + 1, total


def weekly_audience():
    """Кому приходит воскресный отчёт: все, кто хоть раз играл в мини-аппе."""
    with _con() as con:
        rows = con.execute("SELECT user_id FROM users WHERE state_json IS NOT NULL").fetchall()
    return [r[0] for r in rows]


# ── напоминания о продлении ──
def sub_reminder_targets():
    """(uid, осталось дней, дата окончания) для тех, у кого 3, 1 или 0 дней."""
    today = date.today()
    out = []
    with _con() as con:
        for uid, until in con.execute(
                "SELECT user_id, sub_until FROM users WHERE sub_until IS NOT NULL"
        ).fetchall():
            try:
                d = (date.fromisoformat(until) - today).days
            except ValueError:
                continue
            if d in (3, 1, 0):
                out.append((uid, d, until))
    return out


def reminded(uid, kind):
    with _con() as con:
        row = con.execute(
            "SELECT sent_on FROM reminders WHERE user_id=? AND kind=?", (uid, kind)
        ).fetchone()
    return bool(row and row[0] == date.today().isoformat())


def mark_reminded(uid, kind):
    with _con() as con:
        con.execute(
            "INSERT OR REPLACE INTO reminders(user_id, kind, sent_on) VALUES(?,?,?)",
            (uid, kind, date.today().isoformat()),
        )
