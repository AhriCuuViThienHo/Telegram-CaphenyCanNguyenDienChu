from html import escape
from telegram import Update
from telegram.ext import ContextTypes, CommandHandler
from database import add_user
from middlewares import ban_check

@ban_check
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username, user.full_name)

    await update.message.reply_text(
        f"Xin chào {user.first_name}!\n"
        f"Bot đã sẵn sàng.\n\n"
        f"Gõ /menu để xem nút bấm.\n"
        f"Gõ /id để xem ID Telegram của bạn."
    )

@ban_check
async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    # Nếu reply vào tin nhắn người khác → hiện ID người đó
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        target = update.message.reply_to_message.from_user
        uname = f"@{escape(target.username)}" if target.username else "không có"
        name = escape(target.full_name or "")
        await update.message.reply_text(
            f"👤 <b>Thông tin người được reply</b>\n"
            f"ID: <code>{target.id}</code>\n"
            f"Username: {uname}\n"
            f"Tên: {name}",
            parse_mode="HTML"
        )
        return

    uname = f"@{escape(user.username)}" if user.username else "không có"
    name = escape(user.full_name or "")
    await update.message.reply_text(
        f"🆔 <b>ID của bạn</b>\n"
        f"User ID: <code>{user.id}</code>\n"
        f"Username: {uname}\n"
        f"Tên: {name}",
        parse_mode="HTML"
    )

start_handler = CommandHandler("start", start)
id_handler = CommandHandler("id", my_id)
