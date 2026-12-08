import logging
import random
import time
from collections import deque

import httpx
from telegram import Update, InputFile, constants
from telegram.ext import ContextTypes, CommandHandler
from middlewares import ban_check, anti_spam

logger = logging.getLogger(__name__)

API_URL = "https://ahri-66a7bbgvp-sylvaire.vercel.app/api/video/cosplay"
API_TIMEOUT = 12.0
SEND_TIMEOUT = 45.0

# Cache link gần đây → lần sau gửi ngay, không chờ API
_video_cache: deque[str] = deque(maxlen=30)
_last_api_ok = 0.0

# Giữ 1 client dùng lại (keep-alive) cho nhanh
_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(API_TIMEOUT, connect=8.0),
            follow_redirects=True,
            headers={"User-Agent": "TelegramBot/1.0"},
            limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
        )
    return _client


async def fetch_video_url(use_cache_first: bool = True) -> str | None:
    """Lấy URL video. Ưu tiên cache nếu API chậm."""
    global _last_api_ok

    client = _get_client()
    try:
        resp = await client.get(API_URL)
        resp.raise_for_status()
        data = resp.json()
        if data.get("status"):
            url = data.get("url") or data.get("data")
            if isinstance(url, str) and url.startswith("http"):
                if url not in _video_cache:
                    _video_cache.append(url)
                _last_api_ok = time.time()
                return url
    except Exception as e:
        logger.warning("API cosplay lỗi: %s", e)

    # Fallback cache khi API fail / chậm
    if use_cache_first and _video_cache:
        return random.choice(list(_video_cache))
    return None


async def warm_cosplay_api(context: ContextTypes.DEFAULT_TYPE | None = None):
    """Làm nóng API + nạp cache (chạy nền)."""
    url = await fetch_video_url(use_cache_first=False)
    if url:
        logger.info("Cosplay cache: %d link", len(_video_cache))


@ban_check
@anti_spam
async def cosplay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Gửi video cosplay — tối ưu tốc độ."""
    chat_id = update.effective_chat.id

    # Hiện "đang upload video..." trên UI Telegram (nhanh, không tạo tin nhắn)
    try:
        await context.bot.send_chat_action(
            chat_id=chat_id,
            action=constants.ChatAction.UPLOAD_VIDEO,
        )
    except Exception:
        pass

    video_url = await fetch_video_url(use_cache_first=True)
    if not video_url:
        await update.message.reply_text("❌ Không lấy được video, thử lại sau.")
        return

    # Gửi bằng URL — Telegram tự tải (nhanh nhất)
    try:
        await update.message.reply_video(
            video=video_url,
            caption="🎬 Cosplay",
            supports_streaming=True,
            read_timeout=SEND_TIMEOUT,
            write_timeout=SEND_TIMEOUT,
            connect_timeout=15,
            pool_timeout=15,
        )
        return
    except Exception as e:
        logger.warning("Gửi URL fail (%s), fallback download", e)

    # Fallback: tải về rồi gửi (chậm hơn)
    try:
        await context.bot.send_chat_action(chat_id=chat_id, action=constants.ChatAction.UPLOAD_VIDEO)
        client = _get_client()
        video_resp = await client.get(video_url, timeout=30.0)
        video_resp.raise_for_status()
        content = video_resp.content
        if len(content) < 1000:
            await update.message.reply_text("❌ Video không hợp lệ.")
            return

        await update.message.reply_video(
            video=InputFile(content, filename="cosplay.mp4"),
            caption="🎬 Cosplay",
            supports_streaming=True,
            read_timeout=90,
            write_timeout=90,
        )
    except Exception as e:
        logger.exception("Cosplay fallback lỗi")
        await update.message.reply_text(f"❌ Gửi video thất bại: {e.__class__.__name__}")


cosplay_handler = CommandHandler("cosplay", cosplay)


def setup_cosplay_jobs(app):
    """Gọi từ bot.py để warm API định kỳ."""
    if not app.job_queue:
        return
    # Warm ngay sau 3s, rồi mỗi 10 phút
    app.job_queue.run_once(warm_cosplay_api, when=3)
    app.job_queue.run_repeating(warm_cosplay_api, interval=600, first=60)
