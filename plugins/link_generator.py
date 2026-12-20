#(©)CodeXBotz

import os
import ssl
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


def _fetch_short_url(long_url: str):
    if not SHORTENER_API:
        return "", "API key missing"
    try:
        encoded_url = urllib.parse.quote(long_url, safe="")
        api_url = f"{SHORTENER_BASE}?api={SHORTENER_API}&url={encoded_url}&format=text"
        req = urllib.request.Request(
            api_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "*/*",
            },
        )
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="ignore").strip()
        if raw.startswith("http"):
            return raw.splitlines()[0].strip(), ""
        try:
            data = json.loads(raw)
            for key in ("shortenedUrl", "short_url", "shorturl", "url", "link"):
                if isinstance(data, dict) and data.get(key):
                    return str(data[key]).strip(), ""
            if isinstance(data, dict) and data.get("message"):
                return "", str(data["message"])
        except Exception:
            pass
        return "", raw[:120] or "Empty API response"
    except Exception as e:
        return "", str(e)


async def shorten_url(long_url: str):
    return await asyncio.to_thread(_fetch_short_url, long_url)


# --- AUTO-BATCH ON DB CHANNEL FORWARD (group=1 avoids channel_post.py conflict) ---
batch_buffer = {"first_id": None, "last_id": None, "count": 0, "task": None}


async def _finalize_auto_batch(client: Client):
    await asyncio.sleep(35)
    first_id = batch_buffer["first_id"]
    last_id = batch_buffer["last_id"]
    count = batch_buffer["count"]

    batch_buffer["first_id"] = None
    batch_buffer["last_id"] = None
    batch_buffer["count"] = 0
    batch_buffer["task"] = None

    if not first_id or not last_id or not client.db_channel:
        return

    if first_id > last_id:
        first_id, last_id = last_id, first_id

    print(f"[AUTO-BATCH] Finalizing batch: first_id={first_id}, last_id={last_id}, count={count}")

    db_id = abs(client.db_channel.id)
    if first_id == last_id:
        raw_str = f"get-{first_id * db_id}"
    else:
        raw_str = f"get-{first_id * db_id}-{last_id * db_id}"

    base64_string = await encode(raw_str)
    direct_link = f"https://t.me/{client.username}?start={base64_string}"
    short_link, err = await shorten_url(direct_link)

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
            f"<b>🤖 Direct Link:</b> <code>{direct_link}</code>\n"
            f"<b>⚠️ Shortener note:</b> <code>{err}</code>"
        )
        btn_url = direct_link

    admin_list = list(ADMINS) if isinstance(ADMINS, (list, tuple, set)) else [ADMINS]
    for admin_id in admin_list:
        try:
            await client.send_message(
                chat_id=admin_id,
                text=msg_text,
                disable_web_page_preview=True,
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("🔁 Share URL", url=f"https://telegram.me/share/url?url={btn_url}")]]
                ),
            )
            break
        except Exception as e:
            print(f"Failed to send auto-batch DM to {admin_id}: {e}")


@Bot.on_message(filters.channel & (filters.video | filters.document), group=1)
async def watch_db_channel(client: Client, message: Message):
    if not client.db_channel or message.chat.id != client.db_channel.id:
        return

    if batch_buffer["first_id"] is None:
        batch_buffer["first_id"] = message.id
    batch_buffer["last_id"] = message.id
    batch_buffer["count"] += 1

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

    string = f"get-{f_msg_id * abs(client.db_channel.id)}-{s_msg_id * abs(client.db_channel.id)}"
    base64_string = await encode(string)
    link = f"https://t.me/{client.username}?start={base64_string}"
    short_link, err = await shorten_url(link)

    if short_link:
        out = f"<b>Here is your link</b>\n\n<b>🔗 Short:</b> <code>{short_link}</code>\n<b>🤖 Direct:</b> <code>{link}</code>"
        share_target = short_link
    else:
        out = f"<b>Here is your link</b>\n\n<b>🤖 Direct:</b> <code>{link}</code>\n<b>⚠️ Shortener:</b> <code>{err}</code>"
        share_target = link

    reply_markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔁 Share URL", url=f"https://telegram.me/share/url?url={share_target}")]])
    await second_message.reply_text(out, quote=True, reply_markup=reply_markup, disable_web_page_preview=True)


@Bot.on_message(filters.private & filters.user(ADMINS) & filters.command("genlink"))
async def link_generator(client: Client, message: Message):
    while True:
        try:
            channel_message = await client.ask(
                text="Forward Message from the DB Channel (with Quotes)..\nor Send the DB Channel Post link",
                chat_id=message.from_user.id,
                filters=(filters.forwarded | (filters.text & ~filters.forwarded)),
                timeout=60,
            )
        except Exception:
            return
        msg_id = await get_message_id(client, channel_message)
        if msg_id:
            break
        await channel_message.reply("❌ Error\n\nthis Forwarded Post is not from my DB Channel or this Link is not taken from DB Channel", quote=True)

    base64_string = await encode(f"get-{msg_id * abs(client.db_channel.id)}")
    link = f"https://t.me/{client.username}?start={base64_string}"
    short_link, err = await shorten_url(link)

    if short_link:
        out = f"<b>Here is your link</b>\n\n<b>🔗 Short:</b> <code>{short_link}</code>\n<b>🤖 Direct:</b> <code>{link}</code>"
        share_target = short_link
    else:
        out = f"<b>Here is your link</b>\n\n<b>🤖 Direct:</b> <code>{link}</code>\n<b>⚠️ Shortener:</b> <code>{err}</code>"
        share_target = link

    reply_markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔁 Share URL", url=f"https://telegram.me/share/url?url={share_target}")]])
    await channel_message.reply_text(out, quote=True, reply_markup=reply_markup, disable_web_page_preview=True)
