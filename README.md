# Telegram Multi-Platform Downloader (starter)

Python Telegram bot starter for user-provided, publicly accessible media URLs from YouTube, Instagram, Facebook, Pinterest and Pornhub. It uses `yt-dlp` for metadata/format selection and downloads, FastAPI for webhook + temporary direct-download URLs, and `python-telegram-bot` for Telegram interactions.

## Important limits and safety
- Use only media you own, have permission to download, or that is otherwise lawful to download. The bot does not bypass DRM, paywalls, private accounts, login walls, or age/access controls.
- Pornhub is adult-only. The bot includes an 18+ confirmation gate; it is not an age-verification service.
- “Unlimited” is not possible on free hosting. Telegram Bot API upload limits, provider CPU/RAM/disk/bandwidth/egress limits, sleeping instances, and source-site restrictions still apply.
- Direct links are temporary and served by this same app. On free hosting, local disk may be ephemeral and the app may sleep; do not treat these links as permanent storage.
- Standard Telegram Bot API upload size is limited. Files too large to upload will be provided as a temporary direct link when the host remains available.

## Features
- Immediate 🍻 reaction (if the chat and bot permissions/API support it).
- Animated “Fetching data” status while metadata is extracted.
- Quality buttons based on formats actually returned by the extractor.
- Download selected quality; send as Telegram video/document when upload is within the configured threshold.
- Temporary direct-download URL as a fallback and alongside successful uploads.
- Per-user concurrency guard and automatic temporary-file cleanup.
- Webhook endpoint and `/health` for web hosting.

## Local setup
1. Install Python 3.11+ and FFmpeg.
2. Create a Telegram bot with @BotFather and get a token.
3. Get `API_ID` and `API_HASH` from https://my.telegram.org (needed by this starter's Telegram configuration only if you later add MTProto features; current Bot API flow does not require them).
4. Copy `.env.example` to `.env` and set `BOT_TOKEN`, `PUBLIC_BASE_URL`, and `WEBHOOK_SECRET`.
5. Install dependencies: `pip install -r requirements.txt`
6. Run: `python -m app.main`

For local webhook testing, expose the app using a trusted HTTPS tunnel and set `PUBLIC_BASE_URL` to that HTTPS origin. A public HTTPS URL is required by Telegram webhooks.

## Render
Create a **Web Service** from this repository.
- Build command: `pip install -r requirements.txt`
- Start command: `python -m app.main`
- Add environment variables from `.env.example`.
- Set `PUBLIC_BASE_URL` to the deployed HTTPS URL, e.g. `https://your-service.onrender.com`.
- Free services may sleep and have ephemeral storage/limited resources. Webhook delivery may wake a sleeping service but response latency and reliability are not guaranteed.

## FadeHost
Use the Python application/container option if your free plan permits a long-running ASGI web process and inbound HTTPS traffic. Set the same environment variables and start command. Exact steps depend on the product/plan; do not assume a free plan supports persistent workers, disk, or custom domains.

## Environment variables
See `.env.example`. Keep bot tokens and webhook secrets private. Never commit `.env`.

## Project structure
- `app/main.py` — FastAPI app, webhook, startup/shutdown
- `app/bot.py` — Telegram handlers, age gate, reactions, quality UI
- `app/downloader.py` — URL validation, yt-dlp metadata and download
- `app/storage.py` — temporary file/link registry and cleanup

## Notes about the supplied PornHub-main.zip
The supplied project used Pyrogram, `youtube-dl==2021.6.6`, and `pornhub-api==0.3.0`. Its downloader has a broken concurrency check (`if "some" in active`), can leave user IDs stuck after errors, scans the process working directory for arbitrary `.mp4` files, and its entry point references `pytz`, `datetime`, and `RotatingFileHandler` without importing them. This starter reimplements the useful Telegram flow and uses the maintained `yt-dlp` extractor instead of copying those broken handlers. It does not include the old repository's code. Review the original GPL-3.0 license before redistributing any adapted portions.


## Update notes
- Quality-selection callback IDs use opaque colon-free tokens, fixing parsing of user/message identifiers.
- Selection metadata is retained for up to `SELECTION_TTL_SECONDS` (default 2 hours).
- The selected URL is re-extracted at click time so short-lived media URLs are refreshed.
- `yt-dlp[default]` installs the current yt-dlp release and download/extractor retries are enabled.
- These changes cannot make removed or source-blocked media available; an HTTP 410 from Pornhub may still mean the page is gone or the source is refusing the request.
