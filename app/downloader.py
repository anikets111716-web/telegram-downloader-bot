from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp

ALLOWED_HOSTS = {
    "youtube.com", "youtu.be", "youtube-nocookie.com",
    "instagram.com", "facebook.com", "fb.watch",
    "pinterest.com", "pin.it", "pornhub.com",
}


class UnsafeURL(ValueError):
    pass


@dataclass
class Quality:
    label: str
    format_id: str
    height: int | None
    note: str = ""


def _validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise UnsafeURL("Please send a valid http/https video URL.")
    host = parsed.hostname.lower().rstrip(".")
    if not any(host == domain or host.endswith("." + domain) for domain in ALLOWED_HOSTS):
        raise UnsafeURL("Supported sites: YouTube, Instagram, Facebook, Pinterest and Pornhub.")
    if parsed.username or parsed.password:
        raise UnsafeURL("URLs containing usernames or passwords are not accepted.")
    # Basic SSRF guard for literal IP addresses. Redirect destinations are still controlled by yt-dlp.
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise UnsafeURL("Private or local network URLs are not allowed.")
    except ValueError:
        pass
    return url.strip()


def _extract(url: str) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 3,
        "extractor_retries": 3,
        "fragment_retries": 3,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


async def extract_info(url: str) -> dict:
    safe_url = _validate_url(url)
    return await asyncio.to_thread(_extract, safe_url)


def get_qualities(info: dict) -> list[Quality]:
    formats = info.get("formats") or []
    heights = sorted({int(f["height"]) for f in formats if f.get("height")}, reverse=True)
    if not heights:
        return [Quality("Best available", "best", None)]
    result: list[Quality] = []
    for h in heights[:8]:
        result.append(Quality(f"{h}p", f"bestvideo[height<={h}]+bestaudio/best[height<={h}]", h))
    result.append(Quality("Audio only", "bestaudio/best", None))
    return result


def _download(url: str, format_selector: str, out_dir: Path, max_download_mb: int) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "format": format_selector,
        "outtmpl": str(out_dir / "%(title).100B-%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "extractor_retries": 3,
        "fragment_retries": 5,
        "file_access_retries": 3,
        "restrictfilenames": True,
    }
    if max_download_mb > 0:
        opts["max_filesize"] = max_download_mb * 1024 * 1024
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = Path(ydl.prepare_filename(info))
        # yt-dlp may merge the output to mp4/mkv/webm; resolve actual file by id prefix.
        candidates = sorted(out_dir.glob(f"*{info.get('id', '')}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            return candidates[0]
        if filename.exists():
            return filename
        merged = filename.with_suffix(".mp4")
        if merged.exists():
            return merged
        raise FileNotFoundError("yt-dlp completed but output file was not found")


async def download_video(url: str, format_selector: str, out_dir: Path, max_download_mb: int) -> Path:
    safe_url = _validate_url(url)
    return await asyncio.to_thread(_download, safe_url, format_selector, out_dir, max_download_mb)
