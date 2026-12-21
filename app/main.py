# -*- coding: utf-8 -*-
"""Мнемокод — единый сервер: статика мини-аппа + HTTP API + тонкий бот + напоминания.

Один процесс uvicorn обслуживает всё:
  GET  /            — сам мини-апп (static/index.html)
  GET  /api/health  — проверка живости
  POST /api/init    — стартовая синхронизация (проверка initData, подписка, рейтинг)
  POST /api/save    — сохранение прогресса с клиента (XP, повторения, достижения)
  POST /api/lead    — свежий рейтинг
  POST /api/invoice — счёт Telegram Stars (createInvoiceLink, валюта XTR)

Бот (polling) и цикл напоминаний живут здесь же, в фоне.

Запуск: BOT_TOKEN=... MINIAPP_URL=https://... uvicorn app.main:app --host 0.0.0.0 --port 8000
Без BOT_TOKEN мини-апп и статику отдает всё равно — клиент уходит в офлайн-режим.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from telegram import LabeledPrice

from . import bot as mnbot
from . import core
from . import reminders as mnrem
from . import security

log = logging.getLogger("mnemo")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
MINIAPP_URL = os.getenv("MINIAPP_URL", "").strip().rstrip("/")
BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
SUB_STARS = int(os.getenv("SUB_STARS", "350"))
SUB_DAYS = int(os.getenv("SUB_DAYS", "30"))
STATIC = Path(__file__).resolve().parent.parent / "static" / "index.html"


class ApiReq(BaseModel):
    init_data: str = ""
    state: dict | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    core.ensure_db()
    tg, rem_task = None, None
    if BOT_TOKEN:
        tg = mnbot.build_app(BOT_TOKEN, MINIAPP_URL, SUB_STARS, SUB_DAYS)
        try:
            await tg.initialize()
            me = await tg.bot.get_me()
            app.state.bot_username = BOT_USERNAME or (me.username or "")
            await tg.start()
            await tg.updater.start_polling(
                drop_pending_updates=True,
                allowed_updates=["message", "pre_checkout_query", "callback_query"],
            )
            log.info("Бот подключён: @%s", app.state.bot_username)
        except Exception as e:
            log.warning("Бот не запущен (%s) — API и мини-апп работают без него", e)
        rem_task = asyncio.create_task(mnrem.run_loop(tg.bot))
    else:
        log.warning("BOT_TOKEN не задан — платежи и напоминания выключены, "
                    "мини-апп работает в офлайн-режиме (localStorage)")
    app.state.tg = tg
    yield
    if rem_task:
        rem_task.cancel()
    if tg:
        try:
            if tg.updater:
                await tg.updater.stop()
        except Exception:
            pass
        for meth in ("stop", "shutdown"):
            try:
                await getattr(tg, meth)()
            except Exception:
                pass


app = FastAPI(title="Мнемокод", lifespan=lifespan)


def _auth(req: ApiReq) -> dict:
    if not BOT_TOKEN:
        raise HTTPException(503, "BOT_TOKEN не задан — сервер не может проверить initData")
    try:
        return security.parse_init_data(req.init_data, BOT_TOKEN)
    except ValueError as e:
        raise HTTPException(401, f"initData не прошла проверку: {e}")


@app.get("/api/health")
def health():
    return {"ok": True, "bot": bool(BOT_TOKEN), "demo_unlock": core.demo_unlock()}


@app.get("/")
def index():
    return FileResponse(STATIC, media_type="text/html")


@app.post("/api/init")
async def api_init(req: ApiReq):
    d = _auth(req)
    u = d["user"]
    uid = u["id"]
    core.ensure_user(uid, u.get("first_name", ""), u.get("username", ""))
    sp = d.get("start_param") or ""
    if sp.startswith("ref_") and sp[4:]:
        core.set_ref_by(uid, sp[4:])
    sub = "2099-12-31" if core.demo_unlock() else core.sub_until(uid)
    return {
        "ok": True,
        "bot_username": getattr(app.state, "bot_username", BOT_USERNAME),
        "sub_until": sub,
        "discount": core.has_ref_discount(uid),
        "ref_code": core.get_ref_code(uid),
        "state": core.get_state(uid),
        "lead": {"all": core.leaderboard(10, me=uid),
                 "week": core.leaderboard(10, days=7, me=uid),
                 "month": core.leaderboard(10, days=30, me=uid)},
    }


@app.post("/api/save")
async def api_save(req: ApiReq):
    d = _auth(req)
    uid = d["user"]["id"]
    if req.state is None:
        raise HTTPException(400, "поле state обязательно")
    core.ensure_user(uid, d["user"].get("first_name", ""), d["user"].get("username", ""))
    core.save_state(uid, core.clean_state(req.state))
    return {"ok": True}


@app.post("/api/lead")
async def api_lead(req: ApiReq):
    d = _auth(req)
    uid = d["user"]["id"]
    return {"lead": {"all": core.leaderboard(10, me=uid),
                     "week": core.leaderboard(10, days=7, me=uid),
                     "month": core.leaderboard(10, days=30, me=uid)}}


@app.post("/api/invoice")
async def api_invoice(req: ApiReq):
    d = _auth(req)
    uid = d["user"]["id"]
    if core.demo_unlock():
        return {"error": "Демо-режим: весь контент уже открыт, оплата не требуется."}
    price = core.discounted_price(uid, SUB_STARS)
    tg = app.state.tg
    if tg is None:
        raise HTTPException(503, "Бот не настроен — оплата недоступна (проверьте BOT_TOKEN)")
    try:
        link = await tg.bot.create_invoice_link(
            title="Подписка «Мнемокод» — 30 дней",
            description="Все уроки, тренировки, языки, даты и умные повторения.",
            payload="sub30",
            currency="XTR",
            prices=[LabeledPrice("Подписка на 30 дней", price)],
        )
    except Exception as e:
        raise HTTPException(502, f"Telegram API вернул ошибку: {e}")
    return {"link": link, "price": price}
