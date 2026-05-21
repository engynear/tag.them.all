#!/usr/bin/env python3
"""Telegram-бот: на @all отвечает реплаем с упоминанием всех участников чата."""

from __future__ import annotations

import html
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("tagthemall")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
DATA_PATH = Path(os.environ.get("DATA_PATH", "data.json"))
API_BASE = "https://api.telegram.org/bot{token}/{method}"

ALLOWED_UPDATES = ["message", "chat_member", "my_chat_member"]
POLL_TIMEOUT = 50

ACTIVE_STATUSES = frozenset({"creator", "administrator", "member"})
INACTIVE_STATUSES = frozenset({"left", "kicked", "banned"})

MENTION_RE = re.compile(r"@([A-Za-z0-9_]{4,32})")
ALL_TRIGGER_RE = re.compile(r"@all\b", re.IGNORECASE)


def api(method: str, **params: Any) -> dict[str, Any]:
    if not BOT_TOKEN:
        raise RuntimeError("Задайте переменную окружения BOT_TOKEN")

    body = {k: v for k, v in params.items() if v is not None}
    data = urllib.parse.urlencode(body).encode() if body else None
    url = API_BASE.format(token=BOT_TOKEN, method=method)
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")

    try:
        with urllib.request.urlopen(req, timeout=POLL_TIMEOUT + 10) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"{method} HTTP {exc.code}: {detail}") from exc

    if not payload.get("ok"):
        raise RuntimeError(f"{method} failed: {payload}")
    return payload["result"]


def load_state() -> dict[str, Any]:
    if not DATA_PATH.exists():
        return {"offset": 0, "chats": {}}
    with DATA_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def save_state(state: dict[str, Any]) -> None:
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
    tmp.replace(DATA_PATH)


def chat_key(chat: dict[str, Any]) -> str:
    return str(chat["id"])


def user_from_api(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": user.get("id"),
        "username": (user.get("username") or "").lower() or None,
        "first_name": user.get("first_name") or user.get("username") or "user",
    }


def member_from_username(tag: str) -> dict[str, Any]:
    username = tag.lstrip("@").lower()
    return {
        "user_id": None,
        "username": username,
        "first_name": username,
    }


def member_key(member: dict[str, Any]) -> str:
    if member.get("user_id"):
        return f"id:{member['user_id']}"
    if member.get("username"):
        return f"u:{member['username']}"
    return f"name:{member.get('first_name', '')}"


def get_members(state: dict[str, Any], chat_id: str) -> list[dict[str, Any]]:
    return state.setdefault("chats", {}).setdefault(chat_id, {}).setdefault("members", [])


def upsert_member(members: list[dict[str, Any]], incoming: dict[str, Any]) -> None:
    key = member_key(incoming)
    for idx, existing in enumerate(members):
        if member_key(existing) == key:
            merged = {**existing, **incoming}
            if incoming.get("user_id"):
                merged["user_id"] = incoming["user_id"]
            if incoming.get("username"):
                merged["username"] = incoming["username"]
            members[idx] = merged
            return
    members.append(incoming)


def remove_member(members: list[dict[str, Any]], incoming: dict[str, Any]) -> None:
    key = member_key(incoming)
    members[:] = [m for m in members if member_key(m) != key]


def parse_mentions(text: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for match in MENTION_RE.finditer(text):
        username = match.group(1).lower()
        if username in seen:
            continue
        seen.add(username)
        result.append(member_from_username(username))
    return result


def chat_member_status(chat_member: dict[str, Any]) -> str:
    return chat_member.get("status", "")


def is_active_member(chat_member: dict[str, Any]) -> bool:
    status = chat_member_status(chat_member)
    if status in INACTIVE_STATUSES:
        return False
    if status == "restricted":
        return bool(chat_member.get("is_member", True))
    return status in ACTIVE_STATUSES


def format_mention(member: dict[str, Any]) -> str:
    name = html.escape(member.get("first_name") or "user")
    user_id = member.get("user_id")
    username = member.get("username")
    if user_id:
        return f'<a href="tg://user?id={user_id}">{name}</a>'
    if username:
        return f"@{html.escape(username)}"
    return name


def build_all_reply(members: list[dict[str, Any]]) -> str:
    if not members:
        return (
            "Список участников пуст. Задайте его командой:\n"
            "<code>/setmembers @user1 @user2 ...</code>"
        )

    parts: list[str] = []
    for member in members:
        piece = format_mention(member)
        candidate = piece if not parts else f"{' '.join(parts)} {piece}"
        if len(candidate) > 3800:
            omitted = len(members) - len(parts)
            tail = f"\n\n…и ещё {omitted} (лимит длины сообщения)" if omitted else ""
            return " ".join(parts) + tail
        parts.append(piece)
    return " ".join(parts)


def send_reply(chat_id: int, reply_to: int, text: str) -> None:
    api(
        "sendMessage",
        chat_id=chat_id,
        text=text,
        reply_to_message_id=reply_to,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


def send_text(chat_id: int, text: str) -> None:
    api(
        "sendMessage",
        chat_id=chat_id,
        text=text,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


def handle_setmembers(state: dict[str, Any], chat_id: str, text: str) -> str:
    members = parse_mentions(text)
    if not members:
        return "Укажите участников: <code>/setmembers @user1 @user2</code>"
    state.setdefault("chats", {})[chat_id] = {"members": members}
    return f"Список обновлён: {len(members)} участник(ов)."


def handle_addmembers(state: dict[str, Any], chat_id: str, text: str) -> str:
    incoming = parse_mentions(text)
    if not incoming:
        return "Укажите участников: <code>/addmembers @user1</code>"
    members = get_members(state, chat_id)
    for member in incoming:
        upsert_member(members, member)
    return f"Добавлено. Сейчас в списке: {len(members)}."


def handle_removemembers(state: dict[str, Any], chat_id: str, text: str) -> str:
    incoming = parse_mentions(text)
    if not incoming:
        return "Укажите участников: <code>/removemembers @user1</code>"
    members = get_members(state, chat_id)
    for member in incoming:
        remove_member(members, member)
    return f"Удалено. Сейчас в списке: {len(members)}."


def handle_members(state: dict[str, Any], chat_id: str) -> str:
    members = get_members(state, chat_id)
    if not members:
        return "Список пуст. <code>/setmembers @user1 @user2</code>"
    lines = []
    for member in members:
        if member.get("username"):
            lines.append(f"@{member['username']}")
        elif member.get("user_id"):
            lines.append(f"id:{member['user_id']} ({member.get('first_name')})")
        else:
            lines.append(member.get("first_name", "?"))
    return "Участники ({n}):\n".format(n=len(members)) + "\n".join(lines)


HELP_TEXT = """<b>TagThemAll</b>

Напишите в чате <code>@all</code> — бот ответит реплаем и отметит всех из списка.

<b>Команды</b>
/setmembers @a @b — задать список с нуля
/addmembers @a — добавить
/removemembers @a — убрать
/members — показать список

<b>Важно</b>
• Добавьте бота в группу и сделайте <b>администратором</b> — иначе не придут события вступления/выхода.
• В getUpdates нужен тип <code>chat_member</code> (уже включён).
"""


def handle_command(state: dict[str, Any], message: dict[str, Any]) -> bool:
    text = (message.get("text") or "").strip()
    if not text.startswith("/"):
        return False

    chat = message["chat"]
    if chat.get("type") not in ("group", "supergroup"):
        send_text(chat["id"], "Команды работают только в групповых чатах.")
        return True

    chat_id = chat_key(chat)
    cmd, _, args = text.partition(" ")
    cmd = cmd.split("@", 1)[0].lower()

    handlers = {
        "/start": lambda: HELP_TEXT,
        "/help": lambda: HELP_TEXT,
        "/setmembers": lambda: handle_setmembers(state, chat_id, args),
        "/addmembers": lambda: handle_addmembers(state, chat_id, args),
        "/removemembers": lambda: handle_removemembers(state, chat_id, args),
        "/members": lambda: handle_members(state, chat_id),
    }

    if cmd not in handlers:
        return False

    send_text(chat["id"], handlers[cmd]())
    return True


def message_has_all_trigger(message: dict[str, Any]) -> bool:
    for field in ("text", "caption"):
        value = message.get(field)
        if value and ALL_TRIGGER_RE.search(value):
            return True
    return False


def handle_message(state: dict[str, Any], message: dict[str, Any]) -> None:
    chat = message["chat"]
    if chat.get("type") not in ("group", "supergroup"):
        return

    from_user = message.get("from") or {}
    if from_user.get("is_bot"):
        return

    chat_id = chat_key(chat)

    for user in message.get("new_chat_members") or []:
        if not user.get("is_bot"):
            upsert_member(get_members(state, chat_id), user_from_api(user))

    left = message.get("left_chat_member")
    if left and not left.get("is_bot"):
        remove_member(get_members(state, chat_id), user_from_api(left))

    if handle_command(state, message):
        return

    if not message_has_all_trigger(message):
        return

    members = get_members(state, chat_id)
    reply = build_all_reply(members)
    send_reply(chat["id"], message["message_id"], reply)


def handle_chat_member(state: dict[str, Any], update: dict[str, Any]) -> None:
    payload = update.get("chat_member") or update.get("my_chat_member")
    if not payload:
        return

    chat = payload["chat"]
    if chat.get("type") not in ("group", "supergroup"):
        return

    user = payload["new_chat_member"].get("user") or payload["old_chat_member"].get("user")
    if not user or user.get("is_bot"):
        return

    chat_id = chat_key(chat)
    member = user_from_api(user)
    members = get_members(state, chat_id)

    if is_active_member(payload["new_chat_member"]):
        upsert_member(members, member)
        log.info("joined chat %s: %s", chat_id, member_key(member))
    elif not is_active_member(payload["new_chat_member"]):
        remove_member(members, member)
        log.info("left chat %s: %s", chat_id, member_key(member))


def process_update(state: dict[str, Any], update: dict[str, Any]) -> None:
    if "message" in update:
        handle_message(state, update["message"])
    if "chat_member" in update or "my_chat_member" in update:
        handle_chat_member(state, update)


def delete_webhook() -> None:
    try:
        api("deleteWebhook", drop_pending_updates=False)
    except RuntimeError as exc:
        log.warning("deleteWebhook: %s", exc)


def poll_forever() -> None:
    delete_webhook()
    state = load_state()
    log.info("Бот запущен. Данные: %s", DATA_PATH.resolve())

    while True:
        try:
            updates = api(
                "getUpdates",
                offset=state.get("offset", 0),
                timeout=POLL_TIMEOUT,
                allowed_updates=json.dumps(ALLOWED_UPDATES),
            )
        except Exception as exc:
            log.exception("getUpdates: %s", exc)
            time.sleep(3)
            continue

        changed = False
        for update in updates:
            state["offset"] = update["update_id"] + 1
            try:
                process_update(state, update)
            except Exception:
                log.exception("Ошибка обработки update %s", update.get("update_id"))
            changed = True

        if changed:
            save_state(state)


def main() -> None:
    if not BOT_TOKEN:
        print("Укажите BOT_TOKEN в окружении.", file=sys.stderr)
        sys.exit(1)
    poll_forever()


if __name__ == "__main__":
    main()
