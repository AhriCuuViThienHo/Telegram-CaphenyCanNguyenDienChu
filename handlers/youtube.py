"""
YouTube handler — dùng yt-dlp (không phụ thuộc API download bên thứ 3)
- Gửi link YouTube → autodown video
- /ytb <từ khóa> → search + nút tải
- /ytb <link> → chọn MP4 / MP3
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import time
from html import escape
from pathlib import Path

import httpx
import yt_dlp
from telegram import (
    Update,
    InputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    constants,
)
from telegram.ext import (
    ContextTypes,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ApplicationHandlerStop,
)

from database import add_user, save_message
from middlewares import ban_check, anti_spam

logger = logging.getLogger(__name__)

async def safe_edit(message, text: str, **kwargs):
    """edit_message_text nhưng bỏ qua lỗi 'Message is not modified'."""
    try:
        return await message.edit_text(text, **kwargs)
    except Exception as e:
        err = str(e).lower()
        if "not modified" in err or "message is not modified" in err:
            return None
        raise



YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")

# Giới hạn bot Telegram ~50MB
MAX_BYTES = 49 * 1024 * 1024

YT_REGEX = re.compile(
    r"(https?://(?:www\.)?(?:youtube\.com/(?:watch\?v=|shorts/|live/|embed/)|youtu\.be/)[^\s]+)",
    re.IGNORECASE,
)

_store: dict[str, dict] = {}
_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
        )
    return _client


def _store_put(key: str, value: dict, ttl: int = 600):
    _store[key] = {"data": value, "exp": time.time() + ttl}
    if len(_store) > 300:
        now = time.time()
        for k in list(_store.keys())[:80]:
            if _store[k]["exp"] < now:
                _store.pop(k, None)


def _store_get(key: str) -> dict | None:
    item = _store.get(key)
    if not item:
        return None
    if item["exp"] < time.time():
        _store.pop(key, None)
        return None
    return item["data"]


def extract_yt_url(text: str) -> str | None:
    if not text:
        return None
    m = YT_REGEX.search(text)
    return m.group(1) if m else None


def convert_duration(iso: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def format_time(sec: int) -> str:
    h, rem = divmod(int(sec or 0), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


# -------------------- yt-dlp --------------------

def _ydl_info(url: str) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def _ydl_download(url: str, audio_only: bool = False) -> tuple[Path, dict]:
    """Tải về file tạm, trả (path, info)."""
    tmpdir = Path(tempfile.mkdtemp(prefix="ytb_"))
    outtmpl = str(tmpdir / "%(id)s.%(ext)s")

    if audio_only:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
    else:
        # Ưu tiên mp4 <=720p, dưới ~45MB nếu có
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": (
                "bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
                "bv*[height<=720]+ba/"
                "b[height<=720]/"
                "best[ext=mp4]/"
                "best"
            ),
            "outtmpl": outtmpl,
            "merge_output_format": "mp4",
        }

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        # tìm file đã tải
        files = sorted(tmpdir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
        files = [f for f in files if f.is_file() and f.stat().st_size > 500]
        if not files:
            raise FileNotFoundError("yt-dlp không tạo được file")
        return files[0], info or {}


async def ytdlp_info(url: str) -> dict:
    return await asyncio.to_thread(_ydl_info, url)


async def ytdlp_download(url: str, audio_only: bool = False) -> tuple[Path, dict]:
    return await asyncio.to_thread(_ydl_download, url, audio_only)


def cleanup_path(path: Path):
    try:
        parent = path.parent
        path.unlink(missing_ok=True)
        if parent.exists() and parent.name.startswith("ytb_"):
            for f in parent.glob("*"):
                f.unlink(missing_ok=True)
            parent.rmdir()
    except Exception:
        pass


# -------------------- YouTube Data API search --------------------

async def search_youtube(query: str, max_results: int = 8) -> list[dict]:
    if not YOUTUBE_API_KEY:
        raise RuntimeError(
            "Chưa cấu hình YOUTUBE_API_KEY trong .env\n"
            "Hoặc gửi thẳng link YouTube để tải (không cần key)."
        )

    client = _get_client()
    search = await client.get(
        "https://www.googleapis.com/youtube/v3/search",
        params={
            "q": query,
            "key": YOUTUBE_API_KEY,
            "part": "snippet",
            "maxResults": max_results,
            "type": "video",
        },
    )
    search.raise_for_status()
    items = search.json().get("items") or []
    if not items:
        return []

    ids = ",".join(v["id"]["videoId"] for v in items)
    details = await client.get(
        "https://www.googleapis.com/youtube/v3/videos",
        params={"key": YOUTUBE_API_KEY, "part": "contentDetails", "id": ids},
    )
    details.raise_for_status()
    dmap = {d["id"]: d for d in details.json().get("items") or []}

    results = []
    for i, v in enumerate(items, 1):
        vid = v["id"]["videoId"]
        dur = convert_duration(
            dmap.get(vid, {}).get("contentDetails", {}).get("duration", "")
        )
        results.append(
            {
                "index": i,
                "title": v["snippet"]["title"],
                "videoId": vid,
                "duration": dur,
                "durationText": format_time(dur),
                "url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return results


def search_keyboard(token: str, results: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for v in results:
        title = v["title"]
        if len(title) > 40:
            title = title[:37] + "..."
        rows.append(
            [
                InlineKeyboardButton(
                    f"{v['index']}. {title} ({v['durationText']})",
                    callback_data=f"yt:pick:{token}:{v['index']}",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


def format_keyboard(token: str, index: int | None = None, direct: bool = False) -> InlineKeyboardMarkup:
    if direct:
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("🎬 MP4", callback_data=f"yt:direct:{token}:720"),
                    InlineKeyboardButton("🎵 MP3", callback_data=f"yt:direct:{token}:mp3"),
                ]
            ]
        )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🎬 MP4", callback_data=f"yt:dl:{token}:{index}:720"),
                InlineKeyboardButton("🎵 MP3", callback_data=f"yt:dl:{token}:{index}:mp3"),
            ]
        ]
    )


def auto_keyboard(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🎵 Tải MP3", callback_data=f"yt:auto:{token}:mp3")]]
    )


async def send_downloaded(
    bot,
    chat_id: int,
    url: str,
    audio_only: bool,
    status_msg=None,
):
    if status_msg:
        await safe_edit(status_msg, "⏳ yt-dlp đang tải...")

    path, info = await ytdlp_download(url, audio_only=audio_only)
    try:
        size = path.stat().st_size
        if size < 500:
            raise ValueError("File quá nhỏ / không hợp lệ")
        if size > MAX_BYTES:
            raise ValueError(
                f"File ~{size // (1024*1024)}MB > 50MB (giới hạn Telegram bot). Thử MP3."
            )

        title = escape(str(info.get("title") or "YouTube"))
        uploader = escape(str(info.get("uploader") or info.get("channel") or "?"))
        duration = format_time(info.get("duration") or 0)
        views = info.get("view_count")
        views_s = f"{views:,}" if isinstance(views, int) else "?"

        caption = f"{'🎵' if audio_only else '🎬'} <b>{title}</b>\n👤 {uploader}\n⏱ {duration} · 👁 {views_s}"

        if status_msg:
            await safe_edit(status_msg, "📥 Đang gửi file...")

        if audio_only:
            await bot.send_audio(
                chat_id,
                audio=InputFile(path.open("rb"), filename=path.name),
                caption=caption,
                parse_mode="HTML",
                duration=int(info.get("duration") or 0) or None,
                read_timeout=180,
                write_timeout=180,
            )
        else:
            await bot.send_video(
                chat_id,
                video=InputFile(path.open("rb"), filename=path.name if path.suffix else "video.mp4"),
                caption=caption,
                parse_mode="HTML",
                supports_streaming=True,
                duration=int(info.get("duration") or 0) or None,
                read_timeout=180,
                write_timeout=180,
            )
        return info
    finally:
        cleanup_path(path)


# -------------------- /ytb --------------------

@ban_check
@anti_spam
async def ytb_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "Cú pháp:\n"
            "• /ytb <từ khóa> — tìm kiếm\n"
            "• /ytb <link youtube> — chọn MP4/MP3\n"
            "• Hoặc gửi thẳng link YouTube"
        )
        return

    query = " ".join(context.args)
    status = await update.message.reply_text("⏳ Đang xử lý...")

    try:
        url = extract_yt_url(query)
        if url or "youtube.com" in query or "youtu.be" in query:
            url = url or query.strip()
            token = f"d{int(time.time())}{update.effective_user.id % 10000}"
            _store_put(token, {"url": url})
            await safe_edit(status, 
                f"🔗 <code>{escape(url)}</code>\n\nChọn định dạng (yt-dlp):",
                parse_mode="HTML",
                reply_markup=format_keyboard(token, direct=True),
            )
            return

        results = await search_youtube(query)
        if not results:
            await safe_edit(status, "❌ Không tìm thấy video.")
            return

        token = f"s{int(time.time())}{update.effective_user.id % 10000}"
        _store_put(token, {"results": results})

        lines = [f"🔍 <b>Kết quả:</b> <i>{escape(query)}</i>\n"]
        for v in results:
            lines.append(
                f"<b>{v['index']}.</b> {escape(v['title'])}\n⏱ {v['durationText']}"
            )
        text = "\n\n".join(lines)
        if len(text) > 3500:
            text = text[:3490] + "…"

        await safe_edit(status, 
            text,
            parse_mode="HTML",
            reply_markup=search_keyboard(token, results),
            disable_web_page_preview=True,
        )
    except Exception as e:
        logger.exception("ytb_command")
        await safe_edit(status, 
            f"❌ {escape(e.__class__.__name__)}: {escape(str(e)[:150])}",
            parse_mode="HTML",
        )


# -------------------- Autodown link --------------------

@ban_check
@anti_spam
async def handle_youtube_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or not message.text:
        return

    url = extract_yt_url(message.text)
    if not url:
        return

    user = update.effective_user
    add_user(user.id, user.username, user.full_name)
    save_message(user.id, user.username, user.full_name, message.text, message.chat_id)

    status = await message.reply_text("⏳ Đang lấy thông tin YouTube...")
    token = None
    try:
        await context.bot.send_chat_action(message.chat_id, constants.ChatAction.UPLOAD_VIDEO)

        # Lấy info nhanh
        try:
            info = await ytdlp_info(url)
            title = escape(str(info.get("title") or "YouTube"))
            uploader = escape(str(info.get("uploader") or "?"))
            duration = format_time(info.get("duration") or 0)
            await safe_edit(status, 
                f"🎬 <b>{title}</b>\n👤 {uploader}\n⏱ {duration}\n\n⏳ Đang tải bằng yt-dlp...",
                parse_mode="HTML",
            )
            vid = str(info.get("id") or int(time.time()))
        except Exception:
            title = "YouTube"
            vid = str(int(time.time()))
            await safe_edit(status, "⏳ Đang tải bằng yt-dlp...")

        token = f"a{vid}"
        _store_put(token, {"url": url, "title": title})

        path, info = await ytdlp_download(url, audio_only=False)
        try:
            size = path.stat().st_size
            if size > MAX_BYTES:
                await safe_edit(status, 
                    f"❌ Video ~{size // (1024*1024)}MB > 50MB.\nDùng nút MP3 hoặc /ytb chọn MP3.",
                    reply_markup=auto_keyboard(token),
                )
                raise ApplicationHandlerStop

            title = escape(str(info.get("title") or title))
            uploader = escape(str(info.get("uploader") or "?"))
            duration = format_time(info.get("duration") or 0)
            views = info.get("view_count")
            views_s = f"{views:,}" if isinstance(views, int) else "?"

            await safe_edit(status, "📥 Đang gửi video...")
            await message.reply_video(
                video=InputFile(path.open("rb"), filename=path.name or "video.mp4"),
                caption=f"🎬 <b>{title}</b>\n👤 {uploader}\n⏱ {duration} · 👁 {views_s}",
                parse_mode="HTML",
                supports_streaming=True,
                reply_markup=auto_keyboard(token),
                read_timeout=180,
                write_timeout=180,
            )
            await status.delete()
        finally:
            cleanup_path(path)

    except ApplicationHandlerStop:
        raise
    except Exception as e:
        logger.exception("YT autodown")
        try:
            await safe_edit(status, 
                f"❌ Lỗi yt-dlp: {escape(str(e)[:180])}",
                parse_mode="HTML",
                reply_markup=auto_keyboard(token) if token else None,
            )
        except Exception:
            pass
    raise ApplicationHandlerStop


# -------------------- Callbacks --------------------

async def handle_yt_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.data or not query.data.startswith("yt:"):
        return

    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else ""

    try:
        if action == "pick" and len(parts) >= 4:
            token, index = parts[2], int(parts[3])
            data = _store_get(token)
            if not data or "results" not in data:
                await query.answer("Hết hạn, search lại.", show_alert=True)
                return
            video = next((v for v in data["results"] if v["index"] == index), None)
            if not video:
                await query.answer("Không tìm thấy.", show_alert=True)
                return
            await query.answer()
            try:
                await query.edit_message_text(
                    f"📌 <b>{escape(video['title'])}</b>\n"
                    f"⏱ {video['durationText']}\n"
                    f"<code>{escape(video['url'])}</code>\n\nChọn định dạng:",
                    parse_mode="HTML",
                    reply_markup=format_keyboard(token, index=index),
                    disable_web_page_preview=True,
                )
            except Exception as e:
                if "not modified" not in str(e).lower():
                    raise
            return

        url = None
        fmt = "mp3"

        if action == "dl" and len(parts) >= 5:
            token, index, fmt = parts[2], int(parts[3]), parts[4]
            data = _store_get(token)
            if not data:
                await query.answer("Hết hạn.", show_alert=True)
                return
            video = next((v for v in data.get("results", []) if v["index"] == index), None)
            if not video:
                await query.answer("Không tìm thấy.", show_alert=True)
                return
            url = video["url"]
            if fmt == "720" and video.get("duration", 0) > 600:
                fmt = "mp3"
                await query.answer("Video dài → MP3", show_alert=True)
            else:
                await query.answer("Đang tải...")

        elif action == "direct" and len(parts) >= 4:
            token, fmt = parts[2], parts[3]
            data = _store_get(token)
            if not data:
                await query.answer("Hết hạn.", show_alert=True)
                return
            url = data["url"]
            await query.answer("Đang tải...")

        elif action == "auto" and len(parts) >= 4:
            token, fmt = parts[2], parts[3]
            data = _store_get(token)
            if not data:
                await query.answer("Hết hạn, gửi lại link.", show_alert=True)
                return
            url = data["url"]
            await query.answer("Đang tải MP3...")
        else:
            await query.answer()
            return

        chat_id = query.message.chat_id
        status = await context.bot.send_message(chat_id, "⏳ yt-dlp đang tải...")
        await send_downloaded(
            context.bot,
            chat_id,
            url,
            audio_only=(fmt == "mp3"),
            status_msg=status,
        )
        try:
            await status.delete()
        except Exception:
            pass

    except Exception as e:
        logger.exception("yt callback")
        try:
            await query.answer(f"Lỗi: {e.__class__.__name__}", show_alert=True)
        except Exception:
            pass
        try:
            await context.bot.send_message(
                query.message.chat_id,
                f"❌ {escape(str(e)[:200])}",
                parse_mode="HTML",
            )
        except Exception:
            pass


ytb_handler = CommandHandler("ytb", ytb_command)
youtube_link_handler = MessageHandler(
    filters.TEXT
    & ~filters.COMMAND
    & filters.Regex(r"(?i)https?://(?:www\.)?(?:youtube\.com|youtu\.be)/"),
    handle_youtube_link,
)
yt_callback_handler = CallbackQueryHandler(handle_yt_callback, pattern=r"^yt:")
