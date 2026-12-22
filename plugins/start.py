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
    JOIN_REQUEST_ENABLE,
    FORCE_SUB_CHANNEL,
)
from helper_func import subscribed, decode, get_messages, delete_file
from database.database import add_user, del_user, full_userbase, present_user, get_batch

# 5 minutes = 300 seconds
FIVE_MIN_SECONDS = 300
FIVE_MIN_NOTICE = (
    "⚠️ <b>Note:</b> Ye sabhi episodes/files <b>5 minutes</b> baad automatically delete ho jayenge. "
    "Kripya time se pehle save ya forward/share kar lein."
)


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


def _clean_episode_caption(raw_cap: str) -> str:
    if not raw_cap:
        return ""

    credit_pattern = re.compile(
        r'(@\w+|t\.me/|https?://|▣|『|』|\b('
        r'made\s*by|powered\s*by|power\s*by|uploaded\s*by|encoded\s*by|'
        r'brought\s*to\s*you|credit|credits|main\s*channel|channel|'
        r'backup|join|network|telegram|source\s*code'
        r')\b)',
        re.IGNORECASE,
    )

    clean_lines = []
    for line in str(raw_cap).splitlines():
        stripped = line.strip()
        if not stripped:
            clean_lines.append("")
            continue
        if credit_pattern.search(stripped):
            continue
        clean_lines.append(line.rstrip())

    border_pattern = re.compile(r'^[\s━─═\-_*•◆❖◈✦★☆|┌┐└┘├┤┬┴┼]+$')
    while clean_lines and (not clean_lines[-1].strip() or border_pattern.match(clean_lines[-1].strip())):
        clean_lines.pop()
    while clean_lines and (not clean_lines[0].strip() or border_pattern.match(clean_lines[0].strip())):
        clean_lines.pop(0)

    # Collapse multiple blank lines into max one blank line
    compacted = []
    prev_blank = False
    for line in clean_lines:
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        compacted.append(line)
        prev_blank = is_blank

    return html.escape("\n".join(compacted).strip())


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

        for msg in valid_messages:
            clean_cap = _clean_episode_caption(msg.caption or "")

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
                    if copied_msg:
                        track_msgs.append(copied_msg)
                    await asyncio.sleep(1.2)
                    break
                except FloodWait as e:
                    wait_sec = getattr(e, "value", getattr(e, "x", 10))
                    await asyncio.sleep(wait_sec + 2)
                except Exception as e:
                    print(f"Error copying message: {e}")
                    break

        if track_msgs:
            notice_msg = await client.send_message(
                chat_id=user_id,
                text=FIVE_MIN_NOTICE,
                parse_mode=ParseMode.HTML,
            )
            msgs_to_delete = list(track_msgs)
            if notice_msg:
                msgs_to_delete.append(notice_msg)
            asyncio.create_task(_delete_after_delay(msgs_to_delete, FIVE_MIN_SECONDS))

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


async def _delete_after_delay(messages: list, delay_seconds: int):
    await asyncio.sleep(delay_seconds)
    for m in messages:
        try:
            await m.delete()
        except Exception:
            pass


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
