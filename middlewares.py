from functools import wraps
from collections import defaultdict
from time import time
from telegram import Update
from telegram.ext import ContextTypes

from config import is_admin, is_owner
from database import is_banned, is_temp_banned, temp_ban_user

# Cấu hình chống spam
WARN_LIMIT = 5          # Cảnh báo
BAN_LIMIT = 9           # Tạm ban
INTERVAL = 10           # Trong vòng bao nhiêu giây

user_message_times = defaultdict(list)
user_warnings = defaultdict(int)  # Đếm số lần bị cảnh báo

def admin_only(level: str = "admin"):
    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
            user_id = update.effective_user.id
            if level == "owner" and not is_owner(user_id):
                await update.message.reply_text("❌ Chỉ Owner mới dùng được lệnh này.")
                return
            if not is_admin(user_id):
                await update.message.reply_text("❌ Bạn không có quyền sử dụng lệnh này.")
                return
            return await func(update, context, *args, **kwargs)
        return wrapper
    return decorator

def ban_check(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user_id = update.effective_user.id

        if is_banned(user_id):
            await update.message.reply_text("🚫 Bạn đã bị cấm vĩnh viễn.")
            return

        if is_temp_banned(user_id):
            await update.message.reply_text("⏳ Bạn đang bị cấm tạm thời vì spam. Vui lòng chờ hết thời gian.")
            return

        return await func(update, context, *args, **kwargs)
    return wrapper

def anti_spam(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user_id = update.effective_user.id
        now = time()

        # Dọn tin nhắn cũ
        user_message_times[user_id] = [
            t for t in user_message_times[user_id] if now - t < INTERVAL
        ]

        count = len(user_message_times[user_id])

        # Mức tạm ban
        if count >= BAN_LIMIT:
            temp_ban_user(user_id, minutes=20, reason="Flood quá nhiều")
            user_message_times[user_id].clear()
            user_warnings[user_id] = 0
            await update.message.reply_text(
                "🚫 Bạn đã bị **cấm tạm thời 20 phút** vì spam quá nhiều lần.",
                parse_mode="Markdown"
            )
            return

        # Mức cảnh báo
        if count >= WARN_LIMIT:
            user_warnings[user_id] += 1
            await update.message.reply_text(
                f"⚠️ Cảnh báo spam ({user_warnings[user_id]})!\n"
                f"Tiếp tục gửi nhanh sẽ bị cấm tạm thời."
            )
            # Vẫn cho gửi tin, chỉ cảnh báo

        user_message_times[user_id].append(now)
        return await func(update, context, *args, **kwargs)
    return wrapper