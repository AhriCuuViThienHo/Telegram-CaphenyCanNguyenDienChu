import sqlite3
from datetime import datetime, timedelta

DB_NAME = "bot_data.db"

def get_connection():
    conn = sqlite3.connect(DB_NAME, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            joined_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS banned (
            user_id INTEGER PRIMARY KEY,
            reason TEXT,
            banned_by INTEGER,
            banned_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS temp_banned (
            user_id INTEGER PRIMARY KEY,
            reason TEXT,
            expire_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT,
            full_name TEXT,
            message_text TEXT,
            chat_id INTEGER,
            created_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            action TEXT,
            target TEXT,
            detail TEXT,
            created_at TEXT
        )
    """)

    conn.commit()
    conn.close()

# ==================== ADMIN LOG ====================
def log_admin_action(admin_id: int, action: str, target: str = None, detail: str = None):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO admin_logs (admin_id, action, target, detail, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (admin_id, action, target, detail, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_recent_logs(limit: int = 15):
    conn = get_connection()
    cursor = conn.cursor()
    # Đảm bảo bảng tồn tại (phòng trường hợp chưa chạy init_db)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            action TEXT,
            target TEXT,
            detail TEXT,
            created_at TEXT
        )
    """)
    cursor.execute("""
        SELECT * FROM admin_logs
        ORDER BY id DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return rows

# ==================== TỰ ĐỘNG XÓA TIN NHẮN CŨ ====================
def cleanup_old_messages(days: int = 30):
    """Xóa tin nhắn cũ hơn số ngày chỉ định"""
    conn = get_connection()
    cursor = conn.cursor()
    threshold = (datetime.now() - timedelta(days=days)).isoformat()
    cursor.execute("DELETE FROM messages WHERE created_at < ?", (threshold,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted
def add_user(user_id: int, username: str = None, full_name: str = None):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR IGNORE INTO users (user_id, username, full_name, joined_at)
        VALUES (?, ?, ?, ?)
    """, (user_id, username, full_name, datetime.now().isoformat()))
    
    # Cập nhật username nếu có thay đổi
    if username:
        cursor.execute("UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                       (username, full_name, user_id))
    conn.commit()
    conn.close()

def get_user_by_username(username: str):
    if username.startswith("@"):
        username = username[1:]
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,))
    row = cursor.fetchone()
    conn.close()
    return row

def get_user_by_id(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row

def is_banned(user_id: int) -> bool:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM banned WHERE user_id = ?", (user_id,))
    result = cursor.fetchone()
    conn.close()
    return result is not None

def is_temp_banned(user_id: int) -> bool:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT expire_at FROM temp_banned WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return False

    expire_at = datetime.fromisoformat(row["expire_at"])
    if datetime.now() > expire_at:
        # Hết hạn → tự xóa
        remove_temp_ban(user_id)
        return False
    return True

def ban_user(user_id: int, reason: str, banned_by: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO banned (user_id, reason, banned_by, banned_at)
        VALUES (?, ?, ?, ?)
    """, (user_id, reason, banned_by, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def unban_user(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM banned WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def temp_ban_user(user_id: int, minutes: int = 15, reason: str = "Flood"):
    expire = datetime.now() + timedelta(minutes=minutes)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO temp_banned (user_id, reason, expire_at)
        VALUES (?, ?, ?)
    """, (user_id, reason, expire.isoformat()))
    conn.commit()
    conn.close()

def remove_temp_ban(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM temp_banned WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def save_message(user_id: int, username: str, full_name: str, text: str, chat_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO messages (user_id, username, full_name, message_text, chat_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (user_id, username, full_name, text, chat_id, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_user_history(user_id: int, limit: int = 15):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT message_text, created_at FROM messages
        WHERE user_id = ?
        ORDER BY id DESC LIMIT ?
    """, (user_id, limit))
    rows = cursor.fetchall()
    conn.close()
    return rows

def clear_user_history(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def clear_all_history():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM messages")
    conn.commit()
    conn.close()

def get_stats():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM banned")
    total_banned = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM messages")
    total_messages = cursor.fetchone()[0]
    conn.close()
    return total_users, total_banned, total_messages


def get_ban_info(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM banned WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row

def get_temp_ban_info(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM temp_banned WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    expire_at = datetime.fromisoformat(row["expire_at"])
    if datetime.now() > expire_at:
        remove_temp_ban(user_id)
        return None
    return row

def count_user_messages(user_id: int) -> int:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM messages WHERE user_id = ?", (user_id,))
    count = cursor.fetchone()[0]
    conn.close()
    return count

def get_all_user_ids():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM users")
    rows = cursor.fetchall()
    conn.close()
    return [row["user_id"] for row in rows]