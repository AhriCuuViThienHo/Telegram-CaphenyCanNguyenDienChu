import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("Không tìm thấy BOT_TOKEN trong file .env")

# Phân quyền Admin nhiều cấp
# owner > admin
ADMINS = {
    # user_id: level
    5530857497: "owner",      # Thay bằng ID của bạn
    987654321: "admin",
}

def get_admin_level(user_id: int) -> str | None:
    return ADMINS.get(user_id)

def is_owner(user_id: int) -> bool:
    return ADMINS.get(user_id) == "owner"

def is_admin(user_id: int) -> bool:
    return user_id in ADMINS