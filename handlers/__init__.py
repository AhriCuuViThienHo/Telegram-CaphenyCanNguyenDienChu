from .start import start_handler, id_handler
from .help import help_handler
from .admin import (
    ban_handler, unban_handler, stats_handler,
    history_handler, clearhistory_handler, broadcast_handler, logs_handler,
    tempban_handler, untempban_handler, info_handler,
)
from .message import message_handler
from .buttons import menu_handler, button_callback_handler
from .cosplay import cosplay_handler
from .tiktok import tiktok_handler, tt_music_callback_handler
from .youtube import ytb_handler, youtube_link_handler, yt_callback_handler

def get_all_handlers():
    return [
        start_handler,
        id_handler,
        help_handler,
        cosplay_handler,
        ytb_handler,
        ban_handler,
        unban_handler,
        tempban_handler,
        untempban_handler,
        info_handler,
        stats_handler,
        history_handler,
        clearhistory_handler,
        broadcast_handler,
        menu_handler,
        logs_handler,
        yt_callback_handler,
        tt_music_callback_handler,
        button_callback_handler,
        tiktok_handler,
        youtube_link_handler,
        message_handler,
    ]
