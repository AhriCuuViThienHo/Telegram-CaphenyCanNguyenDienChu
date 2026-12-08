import logging
import re
from datetime import datetime, timezone
from html import escape
from urllib.parse import quote

import httpx
from telegram import (
    Update,
    InputFile,
    InputMediaPhoto,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    constants,
)
from telegram.ext import (
    ContextTypes,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ApplicationHandlerStop,
)

from database import add_user, save_message
from middlewares import ban_check, anti_spam

logger = logging.getLogger(__name__)

# Gọi thẳng TikWM — không qua Render/Vercel
TIKWM_API = "https://www.tikwm.com/api/"
API_TIMEOUT = 45.0

TIKTOK_REGEX = re.compile(
    r"(https?://(?:(?:www|vm|vt|m)\.)?tiktok\.com/[^\s]+)",
    re.IGNORECASE,
)

_music_store: dict[str, str] = {}
_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(API_TIMEOUT, connect=12.0),
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
                "Referer": "https://www.tikwm.com/",
                "Origin": "https://www.tikwm.com",
            },
        )
    return _client


def extract_tiktok_url(text: str) -> str | None:
    if not text:
        return None
    m = TIKTOK_REGEX.search(text)
    return m.group(1) if m else None


def _fmt_num(n) -> str:
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return "0"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def normalize_tikwm(payload: dict) -> dict | None:
    """
    Chuyển response TikWM:
      { code, msg, data: { id, title, play, author, ... } }
    thành dict bot đang dùng.
    """
    if not isinstance(payload, dict):
        return None
    if payload.get("code") != 0:
        logger.warning("TikWM code=%s msg=%s", payload.get("code"), payload.get("msg"))
        return None

    d = payload.get("data") or {}
    if not isinstance(d, dict) or not d:
        return None

    author = d.get("author") or {}
    music_info = d.get("music_info") or {}
    images = d.get("images") or []
    if isinstance(images, list):
        images = [u for u in images if isinstance(u, str) and u.startswith("http")]
    else:
        images = []

    is_image = len(images) > 0
    create_time = d.get("create_time") or 0
    try:
        create_iso = (
            datetime.fromtimestamp(int(create_time), tz=timezone.utc).isoformat()
            if create_time
            else ""
        )
    except (TypeError, ValueError, OSError):
        create_iso = ""

    play = d.get("play") or ""
    hdplay = d.get("hdplay") or play
    wmplay = d.get("wmplay") or ""

    return {
        "status": True,
        "type": "image" if is_image else "video",
        "id": str(d.get("id") or ""),
        "title": d.get("title") or "",
        "region": d.get("region") or "",
        "duration": d.get("duration") or 0,
        "create_time": create_time,
        "create_time_iso": create_iso,
        "cover": d.get("cover") or "",
        "origin_cover": d.get("origin_cover") or "",
        "play": play,
        "hdplay": hdplay,
        "wmplay": wmplay,
        "size": d.get("size"),
        "wm_size": d.get("wm_size"),
        "music": d.get("music") or music_info.get("play") or "",
        "music_info": {
            "id": music_info.get("id") or "",
            "title": music_info.get("title") or "",
            "author": music_info.get("author") or "",
            "album": music_info.get("album") or "",
            "duration": music_info.get("duration") or 0,
            "play_url": music_info.get("play") or d.get("music") or "",
            "cover": music_info.get("cover") or "",
        },
        "author": author,
        "author_nickname": author.get("nickname") or "",
        "author_unique": author.get("unique_id") or "",
        "author_id": author.get("id") or "",
        "avatar": author.get("avatar") or "",
        "digg_count": d.get("digg_count") or 0,
        "comment_count": d.get("comment_count") or 0,
        "share_count": d.get("share_count") or 0,
        "play_count": d.get("play_count") or 0,
        "download_count": d.get("download_count") or 0,
        "collect_count": d.get("collect_count") or 0,
        "stats": {
            "likes": _fmt_num(d.get("digg_count")),
            "comments": _fmt_num(d.get("comment_count")),
            "shares": _fmt_num(d.get("share_count")),
            "views": _fmt_num(d.get("play_count")),
            "downloads": _fmt_num(d.get("download_count")),
        },
        "images": images,
        "image_count": len(images),
        "source": "TikWM",
        "powered_by": "Ahri",
        # raw giữ phòng cần
        "_raw": d,
    }


def format_caption(data: dict) -> str:
    title = escape(str(data.get("title") or "Không có tiêu đề"))
    author_nick = escape(str(data.get("author_nickname") or "?"))
    author_unique = escape(str(data.get("author_unique") or "?"))
    region = escape(str(data.get("region") or "?"))
    duration = data.get("duration") or 0
    vid = escape(str(data.get("id") or "?"))
    media_type = escape(str(data.get("type") or "video"))

    stats = data.get("stats") or {}
    likes = escape(str(stats.get("likes") or data.get("digg_count") or 0))
    comments = escape(str(stats.get("comments") or data.get("comment_count") or 0))
    shares = escape(str(stats.get("shares") or data.get("share_count") or 0))
    views = escape(str(stats.get("views") or data.get("play_count") or 0))
    downloads = escape(str(stats.get("downloads") or data.get("download_count") or 0))

    music = data.get("music_info") or {}
    music_title = escape(str(music.get("title") or "—"))
    music_author = escape(str(music.get("author") or "—"))

    create_iso = escape(str(data.get("create_time_iso") or "?"))
    source = escape(str(data.get("source") or data.get("powered_by") or "TikWM"))

    if len(title) > 180:
        title = title[:177] + "..."

    type_label = "🖼 Ảnh" if media_type == "image" else "🎬 Video"
    img_count = data.get("image_count") or len(data.get("images") or [])
    extra_img = f" · {img_count} ảnh" if media_type == "image" and img_count else ""
    duration_line = (
        f"🌍 {region} · ⏱ {duration}s{extra_img}\n"
        if duration
        else f"🌍 {region}{extra_img}\n"
    )

    return (
        f"{type_label} <b>TikTok</b>\n"
        f"<b>{title}</b>\n\n"
        f"👤 <b>Author:</b> {author_nick} (@{author_unique})\n"
        f"🆔 <code>{vid}</code>\n"
        f"{duration_line}"
        f"📅 {create_iso}\n\n"
        f"❤️ {likes} · 💬 {comments} · 🔗 {shares}\n"
        f"👁 {views} · ⬇️ {downloads}\n\n"
        f"🎶 {music_title} — {music_author}\n"
        f"<i>via {source}</i>"
    )


def music_keyboard(video_id: str, has_music: bool) -> InlineKeyboardMarkup | None:
    if not has_music or not video_id:
        return None
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🎵 Tải nhạc", callback_data=f"ttmusic:{video_id}")]]
    )


async def download_tiktok(url: str) -> dict | None:
    """Gọi https://www.tikwm.com/api/?url=...&hd=1"""
    client = _get_client()

    # GET trước
    try:
        resp = await client.get(TIKWM_API, params={"url": url, "hd": 1})
        if resp.status_code == 200:
            data = normalize_tikwm(resp.json())
            if data:
                return data
            logger.warning("TikWM GET code != 0: %s", resp.text[:200])
        else:
            logger.warning("TikWM GET HTTP %s", resp.status_code)
    except Exception as e:
        logger.warning("TikWM GET error: %s", e)

    # POST fallback
    try:
        resp = await client.post(
            TIKWM_API,
            data={"url": url, "hd": "1"},
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                "Referer": "https://www.tikwm.com/",
                "Origin": "https://www.tikwm.com",
            },
        )
        if resp.status_code == 200:
            data = normalize_tikwm(resp.json())
            if data:
                return data
            logger.warning("TikWM POST code != 0: %s", resp.text[:200])
        else:
            logger.warning("TikWM POST HTTP %s", resp.status_code)
    except Exception as e:
        logger.warning("TikWM POST error: %s", e)

    return None


def pick_video_url(data: dict) -> str | None:
    for key in ("hdplay", "play", "wmplay"):
        val = data.get(key)
        if isinstance(val, str) and val.startswith("http"):
            return val
    return None


def pick_music_url(data: dict) -> str | None:
    music_info = data.get("music_info") or {}
    for val in (music_info.get("play_url"), data.get("music")):
        if isinstance(val, str) and val.startswith("http"):
            return val
    return None


async def send_images(message, images: list[str], caption: str, reply_markup=None):
    images = [u for u in images if isinstance(u, str) and u.startswith("http")]
    if not images:
        await message.reply_text("❌ Không có ảnh để gửi.")
        return

    for i in range(0, len(images), 10):
        batch = images[i : i + 10]
        media = []
        for j, url in enumerate(batch):
            if i == 0 and j == 0:
                media.append(
                    InputMediaPhoto(media=url, caption=caption, parse_mode="HTML")
                )
            else:
                media.append(InputMediaPhoto(media=url))
        await message.reply_media_group(
            media=media, read_timeout=120, write_timeout=120
        )

    if reply_markup:
        await message.reply_text("Tùy chọn:", reply_markup=reply_markup)


async def send_video_file(message, video_url: str, caption: str, video_id: str, reply_markup=None):
    try:
        await message.reply_video(
            video=video_url,
            caption=caption,
            parse_mode="HTML",
            supports_streaming=True,
            reply_markup=reply_markup,
            read_timeout=120,
            write_timeout=120,
            connect_timeout=30,
        )
        return True
    except Exception as e:
        logger.warning("Gửi video URL fail: %s", e)

    client = _get_client()
    vresp = await client.get(video_url, timeout=60.0)
    vresp.raise_for_status()
    content = vresp.content
    if len(content) < 1000:
        raise ValueError("Video không hợp lệ")
    if len(content) > 49 * 1024 * 1024:
        raise ValueError("Video >50MB")

    await message.reply_video(
        video=InputFile(content, filename=f"tiktok_{video_id or 'video'}.mp4"),
        caption=caption,
        parse_mode="HTML",
        supports_streaming=True,
        reply_markup=reply_markup,
        read_timeout=180,
        write_timeout=180,
    )
    return True


@ban_check
@anti_spam
async def handle_tiktok(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or not message.text:
        return

    tiktok_url = extract_tiktok_url(message.text)
    if not tiktok_url:
        return

    user = update.effective_user
    add_user(user.id, user.username, user.full_name)
    save_message(
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        text=message.text,
        chat_id=message.chat_id,
    )

    chat_id = message.chat_id
    status = None

    try:
        await context.bot.send_chat_action(
            chat_id=chat_id, action=constants.ChatAction.TYPING
        )
        status = await message.reply_text("⏳ Đang tải TikTok (TikWM)...")

        data = await download_tiktok(tiktok_url)
        if not data:
            await status.edit_text(
                "❌ Không lấy được dữ liệu từ TikWM.\n"
                "Thử link khác hoặc đợi vài phút."
            )
            raise ApplicationHandlerStop

        caption = format_caption(data)
        video_id = str(data.get("id") or "")
        music_url = pick_music_url(data)
        if video_id and music_url:
            _music_store[video_id] = music_url
            if len(_music_store) > 200:
                for k in list(_music_store.keys())[:50]:
                    _music_store.pop(k, None)

        kb = music_keyboard(video_id, bool(music_url))
        media_type = (data.get("type") or "video").lower()

        # ===== ẢNH / SLIDESHOW =====
        if media_type in ("image", "photo", "slideshow"):
            images = data.get("images") or []
            await status.delete()
            status = None
            await send_images(message, images, caption, reply_markup=kb)
            raise ApplicationHandlerStop

        # ===== VIDEO =====
        video_url = pick_video_url(data)
        if not video_url:
            await status.edit_text("❌ Không tìm thấy link video.")
            raise ApplicationHandlerStop

        await context.bot.send_chat_action(
            chat_id=chat_id, action=constants.ChatAction.UPLOAD_VIDEO
        )
        await status.delete()
        status = None
        await send_video_file(
            message, video_url, caption, video_id, reply_markup=kb
        )

    except ApplicationHandlerStop:
        raise
    except httpx.TimeoutException:
        if status:
            try:
                await status.edit_text("⏰ TikWM phản hồi quá chậm.")
            except Exception:
                pass
    except Exception as e:
        logger.exception("TikTok handler error")
        if status:
            try:
                await status.edit_text(f"❌ Lỗi: {escape(str(e)[:120])}")
            except Exception:
                pass

    raise ApplicationHandlerStop


async def handle_tt_music_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.data or not query.data.startswith("ttmusic:"):
        return

    await query.answer("Đang tải nhạc...")
    video_id = query.data.split(":", 1)[1]
    music_url = _music_store.get(video_id)

    if not music_url:
        await query.edit_message_text(
            "❌ Link nhạc đã hết hạn trong bộ nhớ.\nGửi lại link TikTok để tải."
        )
        return

    chat_id = query.message.chat_id if query.message else query.from_user.id

    try:
        await context.bot.send_chat_action(
            chat_id=chat_id, action=constants.ChatAction.UPLOAD_DOCUMENT
        )
        try:
            await context.bot.send_audio(
                chat_id=chat_id,
                audio=music_url,
                caption=f"🎵 Nhạc TikTok `{video_id}`",
                parse_mode="Markdown",
                read_timeout=60,
                write_timeout=60,
            )
            return
        except Exception as e:
            logger.warning("send_audio URL fail: %s", e)

        client = _get_client()
        resp = await client.get(music_url, timeout=45.0)
        resp.raise_for_status()
        content = resp.content
        if len(content) < 500:
            await context.bot.send_message(chat_id, "❌ File nhạc không hợp lệ.")
            return

        await context.bot.send_audio(
            chat_id=chat_id,
            audio=InputFile(content, filename=f"tiktok_{video_id}.mp3"),
            caption=f"🎵 Nhạc TikTok `{video_id}`",
            parse_mode="Markdown",
            read_timeout=90,
            write_timeout=90,
        )
    except Exception as e:
        logger.exception("Tải nhạc lỗi")
        await context.bot.send_message(
            chat_id, f"❌ Không tải được nhạc: {e.__class__.__name__}"
        )


tiktok_filter = filters.TEXT & ~filters.COMMAND & filters.Regex(
    r"(?i)https?://(?:(?:www|vm|vt|m)\.)?tiktok\.com/"
)
tiktok_handler = MessageHandler(tiktok_filter, handle_tiktok)
tt_music_callback_handler = CallbackQueryHandler(
    handle_tt_music_callback, pattern=r"^ttmusic:"
)
