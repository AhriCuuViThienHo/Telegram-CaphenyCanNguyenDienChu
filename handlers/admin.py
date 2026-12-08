from html import escape
from telegram import Update
from telegram.ext import ContextTypes, CommandHandler
from middlewares import admin_only
from database import (
    ban_user, unban_user, get_stats, get_all_user_ids,
    get_user_by_username, get_user_by_id,
    get_user_history, clear_user_history, clear_all_history,
    log_admin_action, get_recent_logs,
    temp_ban_user, remove_temp_ban,
    get_ban_info, get_temp_ban_info, count_user_messages,
)
import asyncio


async def resolve_user(target: str):
    """Hỗ trợ cả ID lẫn @username"""
    if target.startswith("@"):
        user = get_user_by_username(target)
        if not user:
            return None, "Không tìm thấy người dùng này trong database (họ chưa từng /start bot)."
        return user["user_id"], None
    else:
        try:
            user_id = int(target)
            return user_id, None
        except ValueError:
            return None, "ID không hợp lệ."


@admin_only("admin")
async def ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Cú pháp: /ban <user_id | @username> [lý do]")
        return

    target = context.args[0]
    reason = " ".join(context.args[1:]) or "Không có lý do"

    user_id, error = await resolve_user(target)
    if error:
        await update.message.reply_text(error)
        return

    ban_user(user_id, reason, update.effective_user.id)
    log_admin_action(update.effective_user.id, "BAN", str(user_id), reason)
    await update.message.reply_text(
        f"✅ Đã cấm vĩnh viễn `{user_id}`\nLý do: {reason}",
        parse_mode="Markdown"
    )


@admin_only("admin")
async def unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Cú pháp: /unban <user_id | @username>")
        return

    user_id, error = await resolve_user(context.args[0])
    if error:
        await update.message.reply_text(error)
        return

    unban_user(user_id)
    remove_temp_ban(user_id)  # gỡ luôn temp ban nếu có
    log_admin_action(update.effective_user.id, "UNBAN", str(user_id))
    await update.message.reply_text(f"✅ Đã gỡ cấm `{user_id}`", parse_mode="Markdown")


@admin_only("admin")
async def tempban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2:
        await update.message.reply_text(
            "Cú pháp: /tempban <user_id | @username> <phút> [lý do]\n"
            "Ví dụ: /tempban 123456 30 spam"
        )
        return

    target = context.args[0]
    try:
        minutes = int(context.args[1])
        if minutes <= 0 or minutes > 10080:  # tối đa 7 ngày
            raise ValueError
    except ValueError:
        await update.message.reply_text("Số phút không hợp lệ (1 - 10080).")
        return

    reason = " ".join(context.args[2:]) or "Temp ban bởi admin"

    user_id, error = await resolve_user(target)
    if error:
        await update.message.reply_text(error)
        return

    temp_ban_user(user_id, minutes=minutes, reason=reason)
    log_admin_action(update.effective_user.id, "TEMPBAN", str(user_id), f"{minutes}p | {reason}")
    await update.message.reply_text(
        f"⏳ Đã cấm tạm `{user_id}` trong **{minutes} phút**\nLý do: {reason}",
        parse_mode="Markdown"
    )


@admin_only("admin")
async def untempban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Cú pháp: /untempban <user_id | @username>")
        return

    user_id, error = await resolve_user(context.args[0])
    if error:
        await update.message.reply_text(error)
        return

    remove_temp_ban(user_id)
    log_admin_action(update.effective_user.id, "UNTEMPBAN", str(user_id))
    await update.message.reply_text(f"✅ Đã gỡ cấm tạm của `{user_id}`", parse_mode="Markdown")


@admin_only("owner")
async def clearhistory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "Cú pháp:\n/clearhistory <user_id | @username>\n/clearhistory all"
        )
        return

    if context.args[0].lower() == "all":
        clear_all_history()
        log_admin_action(update.effective_user.id, "CLEAR_ALL_HISTORY")
        await update.message.reply_text("✅ Đã xóa toàn bộ lịch sử chat.")
        return

    user_id, error = await resolve_user(context.args[0])
    if error:
        await update.message.reply_text(error)
        return

    clear_user_history(user_id)
    log_admin_action(update.effective_user.id, "CLEAR_HISTORY", str(user_id))
    await update.message.reply_text(f"✅ Đã xóa lịch sử của `{user_id}`", parse_mode="Markdown")


@admin_only("owner")
async def logs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = get_recent_logs(limit=12)
    if not rows:
        await update.message.reply_text("Chưa có log nào.")
        return

    text = "📋 **Log hành động Admin gần đây**\n\n"
    for row in rows:
        time = row["created_at"][5:16].replace("T", " ")
        action = row["action"]
        target = row["target"] or ""
        detail = row["detail"] or ""
        text += f"`{time}` | {action} | {target} {detail}\n"

    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only("admin")
async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    total_users, total_banned, total_messages = get_stats()
    text = (
        "📊 **Thống kê bot**\n\n"
        f"👥 Tổng người dùng: `{total_users}`\n"
        f"🚫 Đang bị cấm: `{total_banned}`\n"
        f"💬 Tổng tin nhắn: `{total_messages}`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only("admin")
async def history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Cú pháp: /history <user_id | @username>")
        return

    user_id, error = await resolve_user(context.args[0])
    if error:
        await update.message.reply_text(error)
        return

    rows = get_user_history(user_id, limit=15)
    if not rows:
        await update.message.reply_text(
            f"Người dùng `{user_id}` chưa có tin nhắn nào.",
            parse_mode="Markdown"
        )
        return

    text = f"📜 **Lịch sử tin nhắn của** `{user_id}`\n\n"
    for row in rows:
        time = row["created_at"][5:16].replace("T", " ")
        msg = row["message_text"] or ""
        if len(msg) > 80:
            msg = msg[:77] + "..."
        text += f"`{time}` | {msg}\n"

    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only("admin")
async def info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Cú pháp: /info <user_id | @username>")
        return

    user_id, error = await resolve_user(context.args[0])
    if error:
        await update.message.reply_text(error)
        return

    user = get_user_by_id(user_id)
    msg_count = count_user_messages(user_id)
    ban = get_ban_info(user_id)
    temp = get_temp_ban_info(user_id)

    if user:
        username = f"@{escape(user['username'])}" if user["username"] else "(không có)"
        full_name = escape(user["full_name"] or "(không có)")
        joined = user["joined_at"][:16].replace("T", " ") if user["joined_at"] else "?"
    else:
        username = "(chưa /start)"
        full_name = "(chưa /start)"
        joined = "?"

    status = "✅ Bình thường"
    extra = ""
    if ban:
        status = "🚫 Cấm vĩnh viễn"
        reason = escape(str(ban["reason"] or "—"))
        banned_at = ban["banned_at"][:16].replace("T", " ") if ban["banned_at"] else "?"
        extra = f"\nLý do ban: {reason}\nBan lúc: <code>{banned_at}</code>"
    elif temp:
        status = "⏳ Cấm tạm"
        reason = escape(str(temp["reason"] or "—"))
        expire = temp["expire_at"][:16].replace("T", " ") if temp["expire_at"] else "?"
        extra = f"\nLý do: {reason}\nHết hạn: <code>{expire}</code>"

    text = (
        f"👤 <b>Thông tin user</b>\n\n"
        f"ID: <code>{user_id}</code>\n"
        f"Username: {username}\n"
        f"Tên: {full_name}\n"
        f"Tham gia: <code>{joined}</code>\n"
        f"Số tin nhắn: <code>{msg_count}</code>\n"
        f"Trạng thái: {status}"
        f"{extra}"
    )
    await update.message.reply_text(text, parse_mode="HTML")


@admin_only("admin")
async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user_ids = get_all_user_ids()

    # Trường hợp reply vào ảnh/video
    if message.reply_to_message and (message.reply_to_message.photo or message.reply_to_message.video):
        media = message.reply_to_message
        caption = " ".join(context.args) if context.args else media.caption

        success = failed = 0
        status_msg = await message.reply_text(f"Đang gửi đến {len(user_ids)} người...")

        for uid in user_ids:
            try:
                if media.photo:
                    await context.bot.send_photo(
                        uid, photo=media.photo[-1].file_id,
                        caption=caption, parse_mode="Markdown"
                    )
                elif media.video:
                    await context.bot.send_video(
                        uid, video=media.video.file_id,
                        caption=caption, parse_mode="Markdown"
                    )
                success += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.05)  # tránh flood limit

        log_admin_action(
            update.effective_user.id, "BROADCAST_MEDIA",
            detail=f"ok={success} fail={failed}"
        )
        await status_msg.edit_text(f"✅ Xong!\nThành công: {success}\nThất bại: {failed}")
        return

    # Broadcast chữ thường
    if not context.args:
        await message.reply_text(
            "Cú pháp:\n/broadcast <nội dung>\nHoặc reply vào ảnh rồi gõ /broadcast"
        )
        return

    text = " ".join(context.args)
    success = failed = 0

    status_msg = await message.reply_text(f"Đang gửi đến {len(user_ids)} người...")

    for uid in user_ids:
        try:
            await context.bot.send_message(uid, text, parse_mode="Markdown")
            success += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    log_admin_action(
        update.effective_user.id, "BROADCAST",
        detail=f"ok={success} fail={failed}"
    )
    await status_msg.edit_text(f"✅ Xong!\nThành công: {success}\nThất bại: {failed}")


# Đăng ký handler
logs_handler = CommandHandler("logs", logs)
ban_handler = CommandHandler("ban", ban)
unban_handler = CommandHandler("unban", unban)
tempban_handler = CommandHandler("tempban", tempban)
untempban_handler = CommandHandler("untempban", untempban)
stats_handler = CommandHandler("stats", stats)
history_handler = CommandHandler("history", history)
info_handler = CommandHandler("info", info)
clearhistory_handler = CommandHandler("clearhistory", clearhistory)
broadcast_handler = CommandHandler("broadcast", broadcast)
