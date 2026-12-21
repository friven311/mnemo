# -*- coding: utf-8 -*-
"""Мнемокод — тонкий бот: /start, приём платежей Telegram Stars, служебные ответы.

Вся игра живёт в Mini App; бот нужен только как «владелец» приложения (токен,
initData, оплата) и как канал напоминаний. Запускать этот файл отдельно не нужно —
его поднимает main.py в том же процессе, что и API.
"""
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.ext import (
    Application, CommandHandler, MessageHandler, PreCheckoutQueryHandler, filters,
)

from . import core


def _open_kb(miniapp_url):
    if not miniapp_url:
        return None
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🧠 Открыть Мнемокод", web_app=WebAppInfo(url=miniapp_url))
    ]])


async def cmd_start(update: Update, ctx):
    u = update.effective_user
    core.ensure_user(u.id, u.first_name, u.username)
    # рефералка: /start ref_КОД — скидка 10% и новому, и пригласившему
    args = ctx.args or []
    if args and args[0].startswith("ref_") and args[0][4:]:
        code = args[0][4:]
        if code != core.get_ref_code(u.id):
            core.set_ref_by(u.id, code)
            await update.effective_message.reply_text(
                "🎁 Реферальная скидка 10% применена к вашей первой оплате подписки — "
                "а ваш друг получил такую же на следующее продление.")
    kb = _open_kb(ctx.bot_data.get("miniapp_url"))
    await update.effective_message.reply_text(
        "🧠 Мнемокод — память на ярких образах.\n\n"
        "Пробный урок бесплатный: за 10 минут запомните пары слов и цепочку — "
        "и убедитесь, что метод работает.\n\n"
        "Открывайте приложение кнопкой ниже.",
        reply_markup=kb,
    )


async def fallback_text(update: Update, ctx):
    """Любое сообщение, кроме команд: направляем в мини-апп."""
    kb = _open_kb(ctx.bot_data.get("miniapp_url"))
    await update.effective_message.reply_text(
        "Игра живёт в мини-аппе — жмите кнопку 🧠 ниже.",
        reply_markup=kb,
    )


async def precheckout(update: Update, ctx):
    """Подтверждение счёта Stars: нам подходит любой payload — подписка одна."""
    await update.pre_checkout_query.answer(ok=True)


async def successful_payment(update: Update, ctx):
    u = update.effective_user
    core.ensure_user(u.id, u.first_name, u.username)
    pay = update.message.successful_payment
    was_active = core.is_subscribed(u.id)
    days = ctx.bot_data["sub_days"] + (3 if was_active else 0)  # раннее продление: +3 дня
    core.grant_ref_bonus(u.id)    # пригласивший тоже получает свою 10%
    core.clear_ref_discount(u.id)  # реферальная скидка разовая
    until = core.extend_sub(u.id, days)
    bonus = " (+3 дня за раннее продление)" if was_active else ""
    await update.effective_message.reply_text(
        f"⭐ Оплата получена ({pay.total_amount} Stars). Подписка активна до {until}{bonus}.\n\n"
        "Открыт весь курс: уроки, тренировки, языки, даты, умные повторения.",
        reply_markup=_open_kb(ctx.bot_data.get("miniapp_url")),
    )


def build_app(token, miniapp_url, sub_stars, sub_days):
    app = Application.builder().token(token).build()
    app.bot_data.update({"miniapp_url": miniapp_url, "sub_stars": sub_stars, "sub_days": sub_days})
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text))
    return app
