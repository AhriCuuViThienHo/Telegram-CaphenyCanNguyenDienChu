import logging
from telegram.ext import Application
from handlers import get_all_handlers

logger = logging.getLogger(__name__)

def load_handlers(app: Application):
    handlers = get_all_handlers()
    for handler in handlers:
        app.add_handler(handler)
        logger.info(f"Loaded: {handler.__class__.__name__}")
    logger.info(f"Tổng cộng {len(handlers)} handler(s)")