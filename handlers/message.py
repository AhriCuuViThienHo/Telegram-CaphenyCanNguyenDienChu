from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters

from database import add_user, save_message
from middlewares import ban_check, anti_spam

@ban_check
@anti_spam
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message

    # Lưu user
    add_user(user.id, user.username, user.full_name)

    # Lưu lịch sử chat
    if message.text:
        save_message(
            user_id=user.id,
            username=user.username,
            full_name=user.full_name,
            text=message.text,
            chat_id=message.chat_id
        )

    # Không trả lời gì cả (tránh bị lỏ)
    # Sau này bạn muốn bot trả lời thông minh thì viết thêm ở đây

message_handler = MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)