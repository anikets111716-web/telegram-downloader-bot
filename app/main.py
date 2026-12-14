from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from telegram import Update
from telegram.ext import Application
import uvicorn

from .bot import build_application
from .storage import TempFileStore

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
PORT = int(os.getenv("PORT", "8000"))

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is required")
if not WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET is required")

bot_app: Application = build_application(BOT_TOKEN)
store = TempFileStore(Path(os.getenv("DOWNLOAD_DIR", "./downloads")), int(os.getenv("TEMP_LINK_TTL_SECONDS", "3600")))


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bot_app.initialize()
    await bot_app.start()
    bot_app.bot_data["store"] = store
    if PUBLIC_BASE_URL:
        await bot_app.bot.set_webhook(
            url=f"{PUBLIC_BASE_URL}/telegram/webhook/{WEBHOOK_SECRET}",
            secret_token=WEBHOOK_SECRET,
            drop_pending_updates=True,
        )
    cleanup_task = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        if PUBLIC_BASE_URL:
            try:
                await bot_app.bot.delete_webhook()
            except Exception:
                pass
        await bot_app.stop()
        await bot_app.shutdown()


async def cleanup_loop() -> None:
    while True:
        store.cleanup()
        await asyncio.sleep(60)


api = FastAPI(title="Telegram Downloader", lifespan=lifespan)


@api.get("/health")
async def health():
    return {"ok": True, "service": "telegram-downloader"}


@api.post(f"/telegram/webhook/{WEBHOOK_SECRET}")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if x_telegram_bot_api_secret_token != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    data = await request.json()
    update = Update.de_json(data, bot_app.bot)
    await bot_app.update_queue.put(update)
    return JSONResponse({"ok": True})


@api.get("/download/{token}")
async def download_link(token: str):
    item = store.get(token)
    if not item:
        raise HTTPException(status_code=404, detail="This temporary link has expired or is unavailable")
    return FileResponse(
        path=item.path,
        filename=item.filename,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{item.filename.replace(chr(34), "")}"'},
    )


if __name__ == "__main__":
    uvicorn.run("app.main:api", host="0.0.0.0", port=PORT, reload=False)
