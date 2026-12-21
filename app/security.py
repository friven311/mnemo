# -*- coding: utf-8 -*-
"""Проверка подписи Telegram initData (Mini App -> сервер).

Алгоритм из официальной документации Telegram:
secret = HMAC_SHA256(key="WebAppData", msg=BOT_TOKEN)
hash   = HMAC_SHA256(key=secret,    msg=data_check_string)
data_check_string — все поля initData, кроме hash, отсортированные по имени.
"""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE_SEC = 86400  # initData действительна сутки после выпуска


def parse_init_data(init_data: str, bot_token: str) -> dict:
    """Возвращает {"user", "start_param", "auth_date"} или бросает ValueError."""
    if not init_data:
        raise ValueError("initData пуста")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    recv_hash = pairs.pop("hash", "")
    if not recv_hash:
        raise ValueError("нет поля hash")
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, recv_hash):
        raise ValueError("подпись не совпала")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except ValueError as e:
        raise ValueError("некорректный auth_date") from e
    if auth_date <= 0 or time.time() - auth_date > MAX_AGE_SEC:
        raise ValueError("initData устарела — переоткройте приложение")
    try:
        user = json.loads(pairs.get("user", "{}"))
    except json.JSONDecodeError as e:
        raise ValueError("некорректный user") from e
    if not isinstance(user, dict) or not user.get("id"):
        raise ValueError("в initData нет user.id")
    return {
        "user": user,
        "start_param": pairs.get("start_param", ""),
        "auth_date": auth_date,
    }
