from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, CommandHandler, CallbackQueryHandler
from middlewares import ban_check

@ban_check
async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [
            InlineKeyboardButton("Thông tin bot", callback_data="info"),
            InlineKeyboardButton("Liên hệ Admin", callback_data="contact"),
        ],
        [
            InlineKeyboardButton("Đóng menu", callback_data="close"),
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("『 Menu 』", reply_markup=reply_markup)

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "info":
        await query.edit_message_text("Đây là bot Telegram được viết bằng python-telegram-bot.")
    elif query.data == "contact":
        await query.edit_message_text("Liên hệ admin qua: @Ahri_SkyCrystal")
    elif query.data == "close":
        await query.edit_message_text("Đã đóng menu.")

menu_handler = CommandHandler("menu", menu)
button_callback_handler = CallbackQueryHandler(button_callback)