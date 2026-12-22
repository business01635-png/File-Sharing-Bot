import re
import html
import asyncio
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.errors import FloodWait, UserIsBlocked, InputUserDeactivated

from bot import Bot
from config import (
    ADMINS,
    FORCE_MSG,
    START_MSG,
    CUSTOM_CAPTION,
    DISABLE_CHANNEL_BUTTON,
    PROTECT_CONTENT,
    START_PIC,
    AUTO_DELETE_TIME,
    AUTO_DELETE_MSG,
    JOIN_REQUEST_ENABLE,
    FORCE_SUB_CHANNEL,
)
from helper_func import subscribed, decode, get_messages, delete_file
from database.database import add_user, del_user, full_userbase, present_user, get_batch


def _episode_sort_key(msg: Message):
    cap = msg.caption or ""
    fname = ""
    if getattr(msg, "video", None) and msg.video.file_name:
        fname = msg.video.file_name
    elif getattr(msg, "document", None) and msg.document.file_name:
        fname = msg.document.file_name

    combined = f"{cap} {fname}"
    ep_match = re.search(r'(?:ep(?:isode)?|e)[\s._:-]*0*(\d+)', combined, re.IGNORECASE)
    msg_id = getattr(msg, "id", 0) or 0

    if ep_match:
        return (0, int(ep_match.group(1)), msg_id)
    return (1, msg_id, msg_id)


@Bot.on_message(filters.command("start") & filters.private & subscribed)
async def start_command(client: Client, message: Message):
    user_id = message.from_user.id
    if not await present_user(user_id):
        try:
            await add_user(user_id)
        except Exception:
            pass

    text = message.text or ""
    parts = text.split(maxsplit=1)

    if len(parts) > 1 and parts[1].strip():
        payload = parts[1].strip()
        db_abs = abs(client.db_channel.id)
        ids = []

        if payload.startswith("batch_"):
            batch_id = payload.replace("batch_", "", 1).strip()
            ids = await get_batch(batch_id)
        else:
            try:
                string = await decode(payload)
                argument = string.split("-")
                if len(argument) == 3:
                    start = int(int(argument[1]) / db_abs)
                    end = int(int(argument[2]) / db_abs)
                    if start <= end:
                        ids = list(range(start, end + 1))
                    else:
                        ids = list(range(end, start + 1))
                elif len(argument) == 2:
                    ids = [int(int(argument[1]) / db_abs)]
            except Exception:
                return

        if not ids:
            return

        temp_msg = await message.reply("Please wait...")
        try:
            raw_messages = await get_messages(client, ids)
        except Exception:
            await temp_msg.delete()
            await message.reply_text("Something went wrong..!")
            return
        await temp_msg.delete()

        valid_messages = [m for m in (raw_messages or []) if m and not getattr(m, "empty", False)]
        valid_messages.sort(key=_episode_sort_key)

        track_msgs = []
        delete_sec = int(AUTO_DELETE_TIME) if AUTO_DELETE_TIME else 0

        for msg in valid_messages:
            raw_cap = "" if not msg.caption else str(msg.caption)
            clean_lines = []
            for line in raw_cap.splitlines():
                if re.search(
                    r'(https?://|t\.me/|\b(made\s*by|powered\s*by|power\s*by|uploaded\s*by|encoded\s*by|brought\s*to\s*you|credit|backup|join)\b)',
                    line,
                    re.IGNORECASE,
                ):
                    continue
                clean_lines.append(line)

            while clean_lines and re.match(r'^[\s━─═\-_*•◆❖◈✦★☆|]+$', clean_lines[-1]):
                clean_lines.pop()
            while clean_lines and re.match(r'^[\s━─═\-_*•◆❖◈✦★☆|]+$', clean_lines[0]):
                clean_lines.pop(0)

            clean_cap = html.escape("\n".join(clean_lines).strip())

            if bool(CUSTOM_CAPTION):
                fname = (
                    msg.document.file_name
                    if getattr(msg, "document", None)
                    else (msg.video.file_name if getattr(msg, "video", None) else "")
                )
                caption = CUSTOM_CAPTION.format(previouscaption=clean_cap, filename=fname or "")
            else:
                caption = clean_cap

            reply_markup = msg.reply_markup if DISABLE_CHANNEL_BUTTON else None

            while True:
                try:
                    copied_msg = await msg.copy(
                        chat_id=user_id,
                        caption=caption,
                        parse_mode=ParseMode.HTML,
                        reply_markup=reply_markup,
                        protect_content=PROTECT_CONTENT,
                    )
                    if delete_sec > 0 and copied_msg:
                        track_msgs.append(copied_msg)
                    await asyncio.sleep(1.2)
                    break
                except FloodWait as e:
                    wait_sec = getattr(e, "value", getattr(e, "x", 10))
                    await asyncio.sleep(wait_sec + 2)
                except Exception as e:
                    print(f"Error copying message: {e}")
                    break

        if delete_sec > 0 and track_msgs:
            delete_data = await client.send_message(
                chat_id=user_id,
                text=AUTO_DELETE_MSG.format(time=delete_sec),
            )
            asyncio.create_task(delete_file(track_msgs, client, delete_data))

        return

    reply_markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("About", callback_data="about"),
                InlineKeyboardButton("Close", callback_data="close"),
            ]
        ]
    )

    formatted_start = START_MSG.format(
        first=message.from_user.first_name,
        last=message.from_user.last_name,
        username=None if not message.from_user.username else "@" + message.from_user.username,
        mention=message.from_user.mention,
        id=user_id,
    )

    if START_PIC:
        await message.reply_photo(
            photo=START_PIC,
            caption=formatted_start,
            reply_markup=reply_markup,
            quote=True,
        )
    else:
        await message.reply_text(
            text=formatted_start,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
            quote=True,
        )


# ===================================================================================== #

WAIT_MSG = """<b>Processing ...</b>"""
REPLY_ERROR = """<code>Use this command as a reply to any telegram message without any spaces.</code>"""

# ===================================================================================== #


@Bot.on_message(filters.command("start") & filters.private)
async def not_joined(client: Client, message: Message):
    if bool(JOIN_REQUEST_ENABLE):
        invite = await client.create_chat_invite_link(
            chat_id=FORCE_SUB_CHANNEL,
            creates_join_request=True,
        )
        button_url = invite.invite_link
    else:
        button_url = client.invitelink

    buttons = [[InlineKeyboardButton("Join Channel", url=button_url)]]

    try:
        buttons.append(
            [
                InlineKeyboardButton(
                    text="Try Again",
                    url=f"https://t.me/{client.username}?start={message.command[1]}",
                )
            ]
        )
    except IndexError:
        pass

    await message.reply(
        text=FORCE_MSG.format(
            first=message.from_user.first_name,
            last=message.from_user.last_name,
            username=None if not message.from_user.username else "@" + message.from_user.username,
            mention=message.from_user.mention,
            id=message.from_user.id,
        ),
        reply_markup=InlineKeyboardMarkup(buttons),
        quote=True,
        disable_web_page_preview=True,
    )


@Bot.on_message(filters.command("users") & filters.private & filters.user(ADMINS))
async def get_users(client: Bot, message: Message):
    msg = await client.send_message(chat_id=message.chat.id, text=WAIT_MSG)
    users = await full_userbase()
    await msg.edit(f"{len(users)} users are using this bot")


@Bot.on_message(filters.private & filters.command("broadcast") & filters.user(ADMINS))
async def send_text(client: Bot, message: Message):
    if message.reply_to_message:
        query = await full_userbase()
        broadcast_msg = message.reply_to_message
        total = 0
        successful = 0
        blocked = 0
        deleted = 0
        unsuccessful = 0

        pls_wait = await message.reply("<i>Broadcasting Message.. This will Take Some Time</i>")
        for chat_id in query:
            try:
                await broadcast_msg.copy(chat_id)
                successful += 1
            except FloodWait as e:
                wait_sec = getattr(e, "value", getattr(e, "x", 10))
                await asyncio.sleep(wait_sec + 1)
                await broadcast_msg.copy(chat_id)
                successful += 1
            except UserIsBlocked:
                await del_user(chat_id)
                blocked += 1
            except InputUserDeactivated:
                await del_user(chat_id)
                deleted += 1
            except Exception:
                unsuccessful += 1
            total += 1

        status = f"""<b><u>Broadcast Completed</u>

Total Users: <code>{total}</code>
Successful: <code>{successful}</code>
Blocked Users: <code>{blocked}</code>
Deleted Accounts: <code>{deleted}</code>
Unsuccessful: <code>{unsuccessful}</code></b>"""

        return await pls_wait.edit(status)

    msg = await message.reply(REPLY_ERROR)
    await asyncio.sleep(8)
    await msg.delete()
