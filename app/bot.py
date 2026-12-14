from __future__ import annotations

import asyncio
import html
import os
import secrets
import time
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReactionTypeEmoji, Update
from telegram.constants import ChatAction
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from .downloader import Quality, download_video, extract_info, get_qualities
from .storage import TempFileStore

AGE_ACCEPTED: set[int] = set()
PENDING: dict[str, dict] = {}
SELECTION_TTL_SECONDS = int(os.getenv("SELECTION_TTL_SECONDS", "7200"))
BUSY: set[int] = set()


def _format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [[InlineKeyboardButton("I am 18+ and agree", callback_data="age:yes")]]
    await update.effective_message.reply_text(
        "Welcome! This bot processes links only for media you are allowed to download. "
        "Pornhub is an adult-only platform. Confirm that you are 18 or older to continue.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def age_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    if q.data == "age:yes":
        AGE_ACCEPTED.add(q.from_user.id)
        await q.edit_message_text("Age confirmation saved for this bot session. Send a supported video URL to begin. 🍻")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "Send a public video URL from YouTube, Instagram, Facebook, Pinterest or Pornhub. "
        "I will show available qualities, then download the selected format. "
        "Use only lawful content you have permission to download."
    )


async def _animated_status(message, stop: asyncio.Event) -> None:
    frames = ["⠋ Fetching data", "⠙ Fetching data.", "⠹ Fetching data..", "⠸ Fetching data..."]
    i = 0
    while not stop.is_set():
        try:
            await message.edit_text(frames[i % len(frames)] + "\nExtracting available qualities…")
        except Exception:
            pass
        i += 1
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.8)
        except asyncio.TimeoutError:
            pass


async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if not user or not message or not message.text:
        return
    if user.id not in AGE_ACCEPTED:
        await message.reply_text("Please use /start and confirm that you are 18+ before continuing.")
        return
    if user.id in BUSY:
        await message.reply_text("Your previous request is still processing. Please wait for it to finish.")
        return
    url = message.text.strip()
    try:
        await context.bot.set_message_reaction(
            chat_id=message.chat_id,
            message_id=message.message_id,
            reaction=[ReactionTypeEmoji("🍻")],
        )
    except Exception:
        # Reaction permissions/API availability vary by chat and bot capabilities.
        pass
    status = await message.reply_text("🔍 Fetching data…")
    stop = asyncio.Event()
    animation = asyncio.create_task(_animated_status(status, stop))
    BUSY.add(user.id)
    try:
        info = await extract_info(url)
        qualities = get_qualities(info)
        title = html.escape(str(info.get("title") or "Untitled video")[:180])
        # Use a colon-free opaque key: Telegram callback_data is split on colons below.
        key = secrets.token_urlsafe(9).replace("-", "_")
        PENDING[key] = {
            "url": url,
            "qualities": qualities,
            "title": title,
            "owner": user.id,
            "created_at": time.time(),
        }
        rows = []
        for idx, quality in enumerate(qualities):
            rows.append([InlineKeyboardButton(quality.label, callback_data=f"q:{key}:{idx}")])
        stop.set()
        await animation
        await status.edit_text(f"✅ <b>Data fetched</b>\n<b>{title}</b>\nChoose an available quality:", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
    except Exception as exc:
        stop.set()
        await animation
        await status.edit_text(f"❌ Could not fetch this link: {html.escape(str(exc)[:500])}")
    finally:
        BUSY.discard(user.id)


async def quality_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    try:
        _, key, index_text = q.data.split(":", 2)
        item = PENDING.get(key)
        if (
            not item
            or item["owner"] != q.from_user.id
            or time.time() - item.get("created_at", 0) > SELECTION_TTL_SECONDS
        ):
            PENDING.pop(key, None)
            await q.edit_message_text("This selection expired. Please send the link again.")
            return
        index = int(index_text)
        if index < 0 or index >= len(item["qualities"]):
            raise ValueError("Invalid quality selection")
        quality: Quality = item["qualities"][index]
    except Exception:
        await q.edit_message_text("Invalid or expired selection. Send the link again.")
        return
    user_id = q.from_user.id
    if user_id in BUSY:
        await q.message.reply_text("A download is already running for you.")
        return
    BUSY.add(user_id)
    status = await q.message.reply_text(f"⬇️ Downloading {quality.label}…")
    try:
        out_dir = Path(os.getenv("DOWNLOAD_DIR", "./downloads")) / str(user_id)
        max_mb = int(os.getenv("MAX_DOWNLOAD_MB", "0"))
        # Re-extract at click time so short-lived media URLs are refreshed by yt-dlp.
        fresh_info = await extract_info(item["url"])
        fresh_qualities = get_qualities(fresh_info)
        matching = next(
            (candidate for candidate in fresh_qualities if candidate.label == quality.label),
            None,
        )
        if matching is None:
            raise RuntimeError("That quality is no longer available. Please send the link again.")
        path = await download_video(item["url"], matching.format_id, out_dir, max_mb)
        size = path.stat().st_size
        store: TempFileStore = context.application.bot_data["store"]
        token = store.add(path, path.name)
        base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
        direct_url = f"{base}/download/{token}" if base else None
        limit = int(os.getenv("TELEGRAM_UPLOAD_LIMIT_MB", "48")) * 1024 * 1024
        caption = f"✅ {quality.label} · {_format_bytes(size)}"
        if size <= limit:
            with path.open("rb") as media:
                if path.suffix.lower() in {".mp4", ".m4v", ".mov", ".webm"}:
                    await q.message.reply_video(video=media, caption=caption, supports_streaming=True)
                else:
                    await q.message.reply_document(document=media, caption=caption)
        else:
            await q.message.reply_text(f"File is too large for this Telegram upload route ({_format_bytes(size)}).")
        if direct_url:
            await q.message.reply_text(f"🔗 Temporary direct download link (expires in {int(os.getenv('TEMP_LINK_TTL_SECONDS','3600')) // 60} min):\n{direct_url}")
        else:
            await q.message.reply_text("Direct link unavailable: set PUBLIC_BASE_URL on the host.")
        await status.delete()
    except Exception as exc:
        await status.edit_text(f"❌ Download failed: {html.escape(str(exc)[:500])}")
    finally:
        BUSY.discard(user_id)
        PENDING.pop(key, None)


def build_application(token: str) -> Application:
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(age_callback, pattern=r"^age:"))
    app.add_handler(CallbackQueryHandler(quality_callback, pattern=r"^q:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))
    return app
