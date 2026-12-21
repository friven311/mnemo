# -*- coding: utf-8 -*-
"""Мнемокод — напоминания о продлении подписки и воскресный отчёт.

Фоновая задача asyncio в том же процессе, что и API: раз в час проверяет, чья
подписка истекает через 3 дня, через 1 день или сегодня, и отправляет сообщение
с кнопкой «Открыть Мнемокод». По воскресеньям каждому, кто играл, приходит
«неделя в цифрах».
"""
import asyncio
import logging
import os

from datetime import date

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from . import core

log = logging.getLogger("reminders")
CHECK_EVERY_SEC = 3600  # раз в час — точность «за 3/1 день» без привязки ко времени


def _kb(miniapp_url):
    if not miniapp_url:
        return None
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🧠 Открыть Мнемокод", web_app=WebAppInfo(url=miniapp_url))
    ]])


def _renewal_text(days_left, until, total, mastered):
    if days_left == 3:
        return (
            f"⏳ До конца подписки — 3 дня (до {until}).\n\n"
            f"За это время вы накопили: {total} элементов в повторениях, "
            f"{mastered} закреплено.\n\n"
            "Без подписки очередь повторений остановится, и кривая забывания "
            "начнёт своё: через месяц от выученного останется меньше трети.\n\n"
            "Продлите сейчас — прогресс сохранится, и новые 30 дней лягут сверху. "
            "А за раннее продление — ещё и +3 дня в подарок."
        )
    if days_left == 1:
        return (
            "⌛ Подписка истекает завтра.\n\n"
            "Прогресс и вся очередь повторений останутся на месте — "
            "но новые уроки и тренировки закроются.\n"
            "Продлите сегодня, чтобы не терять ни дня (+3 дня в подарок)."
        )
    return (
        "🔒 Подписка закончилась сегодня.\n\n"
        "Ваш прогресс цел. Всё откроется сразу после продления — в один тап."
    )


async def check_renewals(bot, kb):
    for uid, d, until in core.sub_reminder_targets():
        kind = f"sub{d}"
        if core.reminded(uid, kind):
            continue
        total, mastered, _due = core.stats_from_state(core.get_state(uid))
        try:
            await bot.send_message(uid, _renewal_text(d, until, total, mastered), reply_markup=kb)
            core.mark_reminded(uid, kind)
            log.info("Напоминание (осталось %s дн.) отправлено: %s", d, uid)
        except Exception as e:  # пользователь мог остановить бота
            log.warning("Не удалось отправить напоминание %s: %s", uid, e)


async def weekly_report(bot):
    if date.today().weekday() != 6:  # воскресенье
        return
    for uid in core.weekly_audience():
        if core.reminded(uid, "weekly"):
            continue
        total, mastered, due = core.stats_from_state(core.get_state(uid))
        rank, total_users = core.rank_of(uid)
        text = (
            "📊 Ваша неделя в «Мнемокоде»:\n"
            f"• элементов в повторениях: {total}\n"
            f"• закреплено (4+ повторений): {mastered}\n"
            f"• пора повторить: {due}\n"
            f"• место в рейтинге памяти: {rank} из {total_users}\n\n"
            "Память любит регулярность — загляните на пару минут сегодня."
        )
        try:
            await bot.send_message(uid, text)
            core.mark_reminded(uid, "weekly")
        except Exception as e:
            log.warning("Не удалось отправить отчёт %s: %s", uid, e)


async def run_loop(bot):
    kb = _kb(os.getenv("MINIAPP_URL", "").strip())
    while True:
        try:
            await check_renewals(bot, kb)
            await weekly_report(bot)
        except Exception:
            log.exception("Ошибка цикла напоминаний")
        await asyncio.sleep(CHECK_EVERY_SEC)
