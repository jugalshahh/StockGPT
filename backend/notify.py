"""
Notifications: Telegram delivery for alerts and order fills, plus the bot that links a chat to an account.

Setup (once, by whoever runs the server):
  1. In Telegram, talk to @BotFather -> /newbot -> copy the token.
  2. Set the TELEGRAM_BOT_TOKEN environment variable (Render dashboard -> Environment) and restart.
Users then press "Connect Telegram" in the app, which opens the bot with a one-time code; the bot links that chat.

The bot is read with long polling (getUpdates), so no public webhook URL is needed. In-app toasts and browser
notifications keep working without Telegram.
"""
import logging
import os
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests
from sqlmodel import Session, select

logger = logging.getLogger("stockgpt.notify")
API = "https://api.telegram.org/bot{token}/{method}"
CODE_TTL = timedelta(minutes=15)
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="notify")
_bot_username: Optional[str] = None


def token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def enabled() -> bool:
    return bool(token())


def _call(method: str, http_timeout: float = 15, **params):
    r = requests.post(API.format(token=token(), method=method), json=params, timeout=http_timeout)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description") or f"Telegram {method} failed")
    return data["result"]


def bot_username() -> Optional[str]:
    global _bot_username
    if _bot_username or not enabled():
        return _bot_username
    try:
        _bot_username = _call("getMe")["username"]
    except Exception as e:
        logger.warning("Telegram getMe failed: %s", e)
    return _bot_username


def send_telegram(chat_id: str, text: str) -> bool:
    if not enabled() or not chat_id:
        return False
    try:
        _call("sendMessage", chat_id=chat_id, text=text[:4000], disable_web_page_preview=True)
        return True
    except Exception as e:
        logger.warning("Telegram send failed: %s", e)
        return False


def notify_user(user_id: int, text: str, kind: str = "alert") -> None:
    """Fire-and-forget: never blocks the broker / alert loops."""
    if not enabled():
        return
    from models import TelegramLink, engine
    with Session(engine) as s:
        link = s.exec(select(TelegramLink).where(TelegramLink.user_id == user_id)).first()
        if not link or not link.chat_id or (kind == "order" and not link.notify_orders):
            return
        chat = link.chat_id
    _POOL.submit(send_telegram, chat, text)


# ------------------------------------------------------------------ linking

def new_link_code(session: Session, user_id: int) -> str:
    from models import TelegramLink
    link = session.exec(select(TelegramLink).where(TelegramLink.user_id == user_id)).first() or TelegramLink(user_id=user_id)
    link.link_code = secrets.token_urlsafe(9).replace("-", "x").replace("_", "y")
    link.code_created_at = datetime.now(timezone.utc)
    session.add(link)
    session.commit()
    return link.link_code


def handle_update(upd: dict) -> Optional[str]:
    """Process one bot update. Returns the reply sent (for tests)."""
    from models import TelegramLink, User, engine
    msg = upd.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat = msg.get("chat") or {}
    chat_id = str(chat.get("id") or "")
    if not chat_id or not text:
        return None
    reply = None
    with Session(engine) as s:
        if text.startswith("/start"):
            code = text.split(maxsplit=1)[1].strip() if " " in text else ""
            link = s.exec(select(TelegramLink).where(TelegramLink.link_code == code)).first() if code else None
            fresh = link and link.code_created_at and \
                datetime.now(timezone.utc) - (link.code_created_at if link.code_created_at.tzinfo else link.code_created_at.replace(tzinfo=timezone.utc)) < CODE_TTL
            if fresh:
                for other in s.exec(select(TelegramLink).where(TelegramLink.chat_id == chat_id, TelegramLink.id != link.id)).all():
                    other.chat_id = None                  # one chat follows one account
                    s.add(other)
                link.chat_id = chat_id
                link.tg_username = (msg.get("from") or {}).get("username") or ""
                link.linked_at = datetime.now(timezone.utc)
                link.link_code = ""
                s.add(link)
                s.commit()
                user = s.get(User, link.user_id)
                reply = (f"Connected to StockGPT account '{user.username if user else ''}'. You'll get price alerts, "
                         "strategy signals and order fills here. Send /stop to disconnect.")
            elif code:
                reply = "That link has expired. Press 'Connect Telegram' in StockGPT again to get a new one."
            else:
                reply = "Open StockGPT -> Alerts -> Notifications and press 'Connect Telegram' to link this chat."
        elif text.startswith("/stop"):
            n = 0
            for link in s.exec(select(TelegramLink).where(TelegramLink.chat_id == chat_id)).all():
                link.chat_id = None
                s.add(link)
                n += 1
            s.commit()
            reply = "Disconnected. You won't get StockGPT alerts here any more." if n else "This chat isn't linked."
        elif text.startswith("/status"):
            link = s.exec(select(TelegramLink).where(TelegramLink.chat_id == chat_id)).first()
            reply = "Linked: alerts will arrive here." if link else "Not linked."
    if reply:
        send_telegram(chat_id, reply)
    return reply


class TelegramBot:
    def __init__(self):
        self._offset = 0
        self.running = False

    def start(self):
        if not enabled() or self.running:
            return
        self.running = True
        threading.Thread(target=self._loop, name="telegram-bot", daemon=True).start()
        logger.info("Telegram bot polling started")

    def _loop(self):
        try:
            _call("deleteWebhook")                      # long polling and webhooks are mutually exclusive
        except Exception:
            pass
        while True:
            try:
                updates = _call("getUpdates", http_timeout=40, offset=self._offset, timeout=30, allowed_updates=["message"])
                for u in updates:
                    self._offset = max(self._offset, u["update_id"] + 1)
                    try:
                        handle_update(u)
                    except Exception as e:
                        logger.error("Telegram update failed: %s", e)
            except Exception as e:
                logger.warning("Telegram polling error: %s", e)
                time.sleep(10)


bot = TelegramBot()
