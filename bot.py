#!/data/data/com.termux/files/usr/bin/python3
import asyncio
import logging
from telegram.ext import Application

from config import BOT_TOKEN
from database import init_db, cleanup_old_messages
from main import load_handlers
from handlers.cosplay import setup_cosplay_jobs

async def auto_cleanup(context):
    """Job chạy mỗi ngày để xóa tin nhắn cũ"""
    deleted = cleanup_old_messages(days=30)
    if deleted > 0:
        logger.info(f"Đã tự động xóa {deleted} tin nhắn cũ.")

# Sửa lỗi "There is no current event loop" trên Python 3.10+ / Termux
try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()
    load_handlers(app)
    setup_cosplay_jobs(app)

    # Lên lịch tự động dọn dẹp mỗi 24 giờ
    if app.job_queue:
        app.job_queue.run_repeating(auto_cleanup, interval=86400, first=10)

    logger.info("Bot đang chạy...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
