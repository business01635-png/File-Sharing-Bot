#(©)CodeXBotz

import os
import json
import asyncio
import urllib.parse
import urllib.request
from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from bot import Bot
from config import ADMINS
from helper_func import encode, get_message_id

SHORTENER_API = os.environ.get("SHORTENER_API", "22a3920f7ead0c234a2c73c13e3f6b5e190f7212").strip()
SHORTENER_BASE = os.environ.get("SHORTENER_BASE", "https://arolinks.com/api").strip()


def _fetch_short_url(long_url: str) -> str:
    if not SHORTENER_API:
        return ""
    try:
        encoded_url = urllib.parse.quote(long_url, safe="")
        api_url = f"{SHORTENER_BASE}?api={SHORTENER_API}&url={encoded_url}&format=text"
        req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="ignore").strip()
        if raw.startswith("http"):
            return raw.splitlines()[0].strip()
        try:
            data = json.loads(raw)
            for key in ("shortenedUrl", "short_url", "shorturl", "url", "link"):
                if isinstance(data, dict) and data.get(key):
                    return str(data[key]).strip()
        except Exception:
            pass
    except Exception as e:
        print(f"Shortener error: {e}")
    return ""


async def shorten_url(long_url: str) -> str:
    return await asyncio.to_thread(_fetch_short_url, long_url)


# --- AUTO-BATCH ON DB CHANNEL FORWARD ---
batch_buffer = {"first_id": None, "last_id": None, "count": 0, "sender_id": None, "task": None}


async def _finalize_auto_batch(client: Client):
    await asyncio.sleep(5)
    first_id = batch_buffer["first_id"]
    last_id = batch_buffer["last_id"]
    count = batch_buffer["count"]
    sender_id = batch_buffer["sender_id"]

    batch_buffer["first_id"] = None
    batch_buffer["last_id"] = None
    batch_buffer["count"] = 0
    batch_buffer["sender_id"] = None
    batch_buffer["task"] = None

    if not first_id or not client.db_channel:
        return

    db_id = abs(client.db_channel.id)
    if first_id == last_id:
        raw_str = f"get-{first_id * db_id}"
    else:
        raw_str = f"get-{first_id * db_id}-{last_id * db_id}"

    base64_string = await encode(raw_str)
    direct_link = f"https://t.me/{client.username}?start={base64_string}"
    short_link = await shorten_url(direct_link)

    admin_list = list(ADMINS) if isinstance(ADMINS, (list, tuple, set)) else [ADMINS]
    target_id = sender_id if (sender_id and sender_id in admin_list) else admin_list[0]

    if short_link:
        msg_text = (
            f"<b>✅ Auto-Batch Ready ({count} Files)</b>\n\n"
            f"<b>🔗 Short Link:</b> <code>{short_link}</code>\n"
            f"<b>🤖 Direct Link:</b> <code>{direct_link}</code>"
        )
        btn_url = short_link
    else:
        msg_text = (
            f"<b>✅ Auto-Batch Ready ({count} Files)</b>\n\n"
            f"<b>🤖 Direct Link:</b> <code>{direct_link}</code>"
        )
        btn_url = direct_link

    try:
        await client.send_message(
            chat_id=target_id,
            text=msg_text,
            disable_web_page_preview=True,
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🔁 Share URL", url=f"https://telegram.me/share/url?url={btn_url}")]]
            ),
        )
    except Exception as e:
        print(f"Failed to send auto-batch DM: {e}")


@Bot.on_message(filters.channel & (filters.video | filters.document))
async def watch_db_channel(client: Client, message: Message):
    if not client.db_channel or message.chat.id != client.db_channel.id:
        return

    if batch_buffer["first_id"] is None:
        batch_buffer["first_id"] = message.id
    batch_buffer["last_id"] = message.id
    batch_buffer["count"] += 1
    if message.from_user:
        batch_buffer["sender_id"] = message.from_user.id

    if batch_buffer["task"] and not batch_buffer["task"].done():
        batch_buffer["task"].cancel()

    batch_buffer["task"] = asyncio.create_task(_finalize_auto_batch(client))


# --- MANUAL /batch & /genlink (WITH AUTO-SHORTENER) ---
@Bot.on_message(filters.private & filters.user(ADMINS) & filters.command("batch"))
async def batch(client: Client, message: Message):
    while True:
        try:
            first_message = await client.ask(
                text="Forward the First Message from DB Channel (with Quotes)..\n\nor Send the DB Channel Post Link",
                chat_id=message.from_user.id,
                filters=(filters.forwarded | (filters.text & ~filters.forwarded)),
                timeout=60,
            )
        except Exception:
            return
        f_msg_id = await get_message_id(client, first_message)
        if f_msg_id:
            break
        await first_message.reply("❌ Error\n\nthis Forwarded Post is not from my DB Channel or this Link is taken from DB Channel", quote=True)

    while True:
        try:
            second_message = await client.ask(
                text="Forward the Last Message from DB Channel (with Quotes)..\nor Send the DB Channel Post Link",
                chat_id=message.from_user.id,
                filters=(filters.forwarded | (filters.text & ~filters.forwarded)),
                timeout=60,
            )
        except Exception:
            return
        s_msg_id = await get_message_id(client, second_message)
        if s_msg_id:
            break
        await second_message.reply("❌ Error\n\nthis Forwarded Post is not from my DB Channel or this Link is taken from DB Channel", quote=True)

    string = f"get-{f_msg_id * abs(client.db_channel.id)}-{s_msg_id * abs(
    
