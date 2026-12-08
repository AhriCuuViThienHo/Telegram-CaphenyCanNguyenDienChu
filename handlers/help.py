from telegram import Update
from telegram.ext import ContextTypes, CommandHandler
from middlewares import ban_check

@ban_check
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "『 **Danh sách lệnh** 』\n\n"
        "/start - Khởi động bot\n"
        "/help - Xem trợ giúp\n"
        "/menu - Mở menu\n"
        "/id - Xem ID của bạn\n"
        "/cosplay - Xem video cosplay ngẫu nhiên\n"
        "/ytb <từ khóa|link> - Tìm / tải YouTube\n"
        "Gửi link TikTok - Tự tải video + thông tin\n"
        "Gửi link YouTube - Tự tải video\n\n"
        "——— **Admin** ———\n"
        "/ban <id|@username> [lý do]\n"
        "/unban <id|@username>\n"
        "/tempban <id|@username> <phút> [lý do]\n"
        "/untempban <id|@username>\n"
        "/info <id|@username>\n"
        "/history <id|@username>\n"
        "/stats\n"
        "/broadcast <nội dung> (hoặc reply ảnh)\n\n"
        "——— **Owner** ———\n"
        "/logs\n"
        "/clearhistory <id|@username>\n"
        "/clearhistory all"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

help_handler = CommandHandler("help", help_command)
