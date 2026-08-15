"""Application entry point for the Telegram e-learning bot."""

from __future__ import annotations

import logging
import os

from telegram import BotCommand, Update
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes

from admin_handlers import build_admin_handlers
from config import ConfigurationError, Settings, load_settings
from database import Database, DatabaseError
from student_handlers import build_student_handlers

LOGGER = logging.getLogger(__name__)


async def post_init(application: Application) -> None:
    """Set the visible command menu after the Telegram client initializes."""

    await application.bot.set_my_commands(
        [
            BotCommand("start", "Open the student menu"),
            BotCommand("help", "Show help"),
            BotCommand("whoami", "Show your Telegram user ID"),
            BotCommand("cancel", "Cancel an active authoring flow"),
            BotCommand("new_module", "Teacher: create a module"),
            BotCommand("add_video", "Teacher: register a video"),
            BotCommand("add_quiz", "Teacher: create a quiz"),
            BotCommand("summary", "Teacher: show progress summary"),
            BotCommand("export_scores", "Teacher: download CSV scores"),
        ]
    )


async def whoami_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Return the caller's numeric Telegram ID for initial configuration."""

    await update.effective_message.reply_text(
        f"Your Telegram user ID is {update.effective_user.id}. "
        "Use this value for ADMIN_TELEGRAM_ID if you are the teacher."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Student commands:\n"
        "/start — open the course menu\n"
        "/help — show this help\n"
        "/cancel — cancel an active flow\n\n"
        "Teacher commands are enabled only for the configured administrator Telegram ID."
    )
    await update.effective_message.reply_text(text)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log unexpected exceptions and send a safe user-facing response."""

    LOGGER.error("Unhandled exception while processing update", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "Something went wrong while processing that request. Please try again shortly."
            )
        except Exception:
            LOGGER.exception("Could not send the error message")


def build_application(settings: Settings) -> Application:
    application = (
        ApplicationBuilder()
        .token(settings.bot_token)
        .concurrent_updates(False)
        .post_init(post_init)
        .build()
    )
    application.bot_data["settings"] = settings
    application.bot_data["db"] = Database(settings)

    for handler in build_admin_handlers(settings):
        application.add_handler(handler)
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("whoami", whoami_command))
    for handler in build_student_handlers():
        application.add_handler(handler)
    application.add_error_handler(error_handler)
    return application


def main() -> None:
    try:
        settings = load_settings()
        logging.basicConfig(
            level=getattr(logging, settings.log_level, logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        application = build_application(settings)
        if settings.use_webhook:
            LOGGER.info("Starting Telegram webhook server on port %s", settings.port)
            application.run_webhook(
                listen="0.0.0.0",
                port=settings.port,
                url_path=f"telegram/{settings.webhook_secret}",
                webhook_url=f"{settings.public_url}/telegram/{settings.webhook_secret}",
                secret_token=settings.webhook_secret,
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=False,
            )
        else:
            LOGGER.info("Starting Telegram long polling")
            application.run_polling(
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=False,
            )
    except ConfigurationError as exc:
        raise SystemExit(f"Configuration error: {exc}") from exc
    except DatabaseError as exc:
        raise SystemExit(f"Database initialization error: {exc}") from exc


if __name__ == "__main__":
    main()
