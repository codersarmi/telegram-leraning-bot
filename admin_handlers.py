"""Teacher-only Telegram handlers.

The teacher is authenticated by Telegram numeric user ID, not by a username
(which can change). All multi-step authoring flows use ConversationHandler.
"""

from __future__ import annotations

import csv
import io
import logging
from typing import Any

from telegram import InputFile, Update
from telegram.ext import (
    CommandHandler,
    ConversationHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import Settings
from database import Database, DatabaseError
from quiz_engine import QuizValidationError, parse_options, validate_question

LOGGER = logging.getLogger(__name__)

NEW_MODULE_TITLE, NEW_MODULE_DESCRIPTION = range(2)
VIDEO_MODULE, VIDEO_TITLE, VIDEO_FILE = range(10, 13)
QUIZ_MODULE, QUIZ_TITLE, QUIZ_QUESTION, QUIZ_OPTIONS, QUIZ_CORRECT = range(20, 25)


def _is_admin(update: Update, settings: Settings) -> bool:
    user = update.effective_user
    return bool(user and user.id == settings.admin_telegram_id)


async def _reject_non_admin(update: Update) -> None:
    if update.effective_message:
        await update.effective_message.reply_text("This command is restricted to the teacher account.")


def _module_position(text: str) -> int:
    position = int(text.strip())
    if position <= 0:
        raise ValueError
    return position


async def start_new_module(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings: Settings = context.application.bot_data["settings"]
    if not _is_admin(update, settings):
        await _reject_non_admin(update)
        return ConversationHandler.END
    context.user_data.pop("new_module", None)
    await update.effective_message.reply_text("Send the new module title, or /cancel.")
    return NEW_MODULE_TITLE


async def receive_module_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["new_module"] = {"title": update.effective_message.text.strip()}
    await update.effective_message.reply_text("Send a short module description, or /cancel.")
    return NEW_MODULE_DESCRIPTION


async def receive_module_description(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db: Database = context.application.bot_data["db"]
    draft = context.user_data.pop("new_module", {})
    try:
        module = db.create_module(draft["title"], update.effective_message.text.strip())
    except (KeyError, DatabaseError) as exc:
        LOGGER.exception("Could not create module")
        await update.effective_message.reply_text(f"Could not create the module: {exc}")
        return ConversationHandler.END
    await update.effective_message.reply_text(
        f"Module created successfully.\nPosition: {module['position']}\nTitle: {module['title']}\n\n"
        "Use /add_video to attach lessons and /add_quiz to author its quiz."
    )
    return ConversationHandler.END


async def start_add_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings: Settings = context.application.bot_data["settings"]
    if not _is_admin(update, settings):
        await _reject_non_admin(update)
        return ConversationHandler.END
    await update.effective_message.reply_text(
        "Send the numeric module position that should receive the video, or /cancel."
    )
    return VIDEO_MODULE


async def receive_video_module(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db: Database = context.application.bot_data["db"]
    try:
        position = _module_position(update.effective_message.text)
        module = db.get_module_by_position(position)
    except (ValueError, DatabaseError):
        module = None
    if not module:
        await update.effective_message.reply_text("That module position does not exist. Send a valid number.")
        return VIDEO_MODULE
    context.user_data["video_draft"] = {"module_id": module["id"], "module_title": module["title"]}
    await update.effective_message.reply_text(
        f"Target module: {module['title']}\nNow send a lesson title, or /cancel."
    )
    return VIDEO_TITLE


async def receive_video_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    title = update.effective_message.text.strip()
    if not title:
        await update.effective_message.reply_text("The lesson title cannot be empty. Send it again.")
        return VIDEO_TITLE
    context.user_data["video_draft"]["title"] = title
    await update.effective_message.reply_text(
        "Now forward or upload the video file to this bot. Telegram will provide the file_id;"
        " the raw file is not stored by the bot."
    )
    return VIDEO_FILE


async def receive_video_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.effective_message
    settings: Settings = context.application.bot_data["settings"]
    video = message.video
    if not video and message.document and (message.document.mime_type or "").startswith("video/"):
        video = message.document
    if not video:
        await message.reply_text("Please send a Telegram video or a video document, or /cancel.")
        return VIDEO_FILE
    file_size = getattr(video, "file_size", None)
    if file_size and file_size > settings.max_video_bytes:
        await message.reply_text("That video exceeds the configured maximum size.")
        return VIDEO_FILE

    db: Database = context.application.bot_data["db"]
    draft = context.user_data.pop("video_draft", {})
    try:
        # The private channel is the canonical CDN/archive. Storing the file_id
        # returned by this copy avoids retaining any local/raw file.
        caption = f"{draft['module_title']} — {draft['title']}"
        if message.video:
            archived = await context.bot.send_video(
                chat_id=settings.storage_channel_id,
                video=video.file_id,
                caption=caption,
                supports_streaming=True,
            )
            archived_media = archived.video
            media_type = "video"
        else:
            archived = await context.bot.send_document(
                chat_id=settings.storage_channel_id,
                document=video.file_id,
                caption=caption,
            )
            archived_media = archived.document
            media_type = "document"
        lesson = db.add_lesson(
            module_id=draft["module_id"],
            title=draft["title"],
            telegram_file_id=archived_media.file_id,
            telegram_message_id=archived.message_id,
            duration_seconds=getattr(video, "duration", None),
            media_type=media_type,
        )
    except (KeyError, DatabaseError) as exc:
        LOGGER.exception("Could not register video")
        await message.reply_text(f"Could not register the video: {exc}")
        return ConversationHandler.END
    except Exception as exc:
        LOGGER.exception("Could not archive video in the private channel")
        await message.reply_text(
            "The video could not be copied to the private storage channel. "
            "Check that the bot is an administrator there and try again."
        )
        return ConversationHandler.END
    await message.reply_text(
        f"Video registered under {draft['module_title']}. Lesson #{lesson['position']} is ready."
    )
    return ConversationHandler.END


async def start_add_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings: Settings = context.application.bot_data["settings"]
    if not _is_admin(update, settings):
        await _reject_non_admin(update)
        return ConversationHandler.END
    await update.effective_message.reply_text(
        "Send the numeric module position for the quiz, or /cancel."
    )
    return QUIZ_MODULE


async def receive_quiz_module(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db: Database = context.application.bot_data["db"]
    try:
        module = db.get_module_by_position(_module_position(update.effective_message.text))
    except (ValueError, DatabaseError):
        module = None
    if not module:
        await update.effective_message.reply_text("That module position does not exist. Send a valid number.")
        return QUIZ_MODULE
    context.user_data["quiz_draft"] = {"module_id": module["id"], "module_title": module["title"]}
    await update.effective_message.reply_text(
        f"Target module: {module['title']}\nSend a quiz title, or /cancel."
    )
    return QUIZ_TITLE


async def receive_quiz_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    title = update.effective_message.text.strip() or "Module Quiz"
    db: Database = context.application.bot_data["db"]
    draft = context.user_data["quiz_draft"]
    try:
        quiz = db.create_quiz(
            module_id=draft["module_id"],
            title=title,
            passing_score_percent=context.application.bot_data["settings"].passing_score_percent,
        )
    except DatabaseError as exc:
        await update.effective_message.reply_text(f"Could not create the quiz: {exc}")
        return ConversationHandler.END
    draft["quiz_id"] = quiz["id"]
    draft["question_number"] = 1
    await update.effective_message.reply_text(
        "Send question 1 text. Send /done when all questions have been added."
    )
    return QUIZ_QUESTION


async def receive_quiz_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.effective_message.text.strip()
    if not text:
        await update.effective_message.reply_text("Question text cannot be empty.")
        return QUIZ_QUESTION
    context.user_data["quiz_draft"]["question_text"] = text
    await update.effective_message.reply_text(
        "Send the answer options, one per line. Use 2 to 6 options."
    )
    return QUIZ_OPTIONS


async def receive_quiz_options(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    options = parse_options(update.effective_message.text)
    if not 2 <= len(options) <= 6:
        await update.effective_message.reply_text("Please send between 2 and 6 non-empty options, one per line.")
        return QUIZ_OPTIONS
    context.user_data["quiz_draft"]["options"] = options
    labels = "\n".join(f"{index + 1}. {option}" for index, option in enumerate(options))
    await update.effective_message.reply_text(
        f"{labels}\n\nSend the number of the correct option."
    )
    return QUIZ_CORRECT


async def receive_quiz_correct(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = context.user_data["quiz_draft"]
    try:
        selected = int(update.effective_message.text.strip()) - 1
        validate_question(draft["question_text"], draft["options"], selected)
        db: Database = context.application.bot_data["db"]
        db.add_question(
            quiz_id=draft["quiz_id"],
            question_text=draft["question_text"],
            options=draft["options"],
            correct_option=selected,
        )
    except (ValueError, QuizValidationError, DatabaseError) as exc:
        await update.effective_message.reply_text(f"Invalid answer or database error: {exc}. Try again.")
        return QUIZ_CORRECT

    draft["question_number"] += 1
    await update.effective_message.reply_text(
        f"Question saved. Send question {draft['question_number']} text, or /done to finish."
    )
    return QUIZ_QUESTION


async def finish_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = context.user_data.pop("quiz_draft", {})
    if not draft:
        await update.effective_message.reply_text("There is no quiz authoring session in progress.")
        return ConversationHandler.END
    db: Database = context.application.bot_data["db"]
    try:
        _, questions = db.get_quiz_for_module(draft["module_id"])
    except DatabaseError as exc:
        await update.effective_message.reply_text(f"Quiz created, but verification failed: {exc}")
        return ConversationHandler.END
    if not questions:
        await update.effective_message.reply_text(
            "Quiz saved without questions. Run /add_quiz again only after deciding the question set."
        )
    else:
        await update.effective_message.reply_text(
            f"Quiz ready for {draft['module_title']} with {len(questions)} question(s)."
        )
    return ConversationHandler.END


async def cancel_admin_flow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    for key in ("new_module", "video_draft", "quiz_draft"):
        context.user_data.pop(key, None)
    await update.effective_message.reply_text("Cancelled.")
    return ConversationHandler.END


async def summary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not _is_admin(update, settings):
        await _reject_non_admin(update)
        return
    try:
        text = context.application.bot_data["db"].summary_text()
        await update.effective_message.reply_text(text)
    except DatabaseError as exc:
        await update.effective_message.reply_text(f"Could not generate the summary: {exc}")


async def export_scores(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not _is_admin(update, settings):
        await _reject_non_admin(update)
        return
    try:
        rows = context.application.bot_data["db"].export_score_rows()
        stream = io.StringIO(newline="")
        fieldnames = [
            "telegram_user_id",
            "username",
            "student_name",
            "module_position",
            "module_title",
            "best_score_percent",
            "attempts_count",
            "completed_at",
            "latest_submitted_at",
        ]
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
        payload = io.BytesIO(stream.getvalue().encode("utf-8"))
        await update.effective_message.reply_document(
            document=InputFile(payload, filename="student_scores.csv"),
            caption=f"Exported {len(rows)} student/module progress row(s).",
        )
    except DatabaseError as exc:
        await update.effective_message.reply_text(f"Could not export scores: {exc}")


def build_admin_handlers(settings: Settings) -> list[Any]:
    """Return the command and conversation handlers to register in the app."""

    cancel = CommandHandler("cancel", cancel_admin_flow)
    new_module = ConversationHandler(
        entry_points=[CommandHandler("new_module", start_new_module)],
        states={
            NEW_MODULE_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_module_title)],
            NEW_MODULE_DESCRIPTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_module_description)],
        },
        fallbacks=[cancel],
        name="new_module_conversation",
        persistent=False,
    )
    add_video = ConversationHandler(
        entry_points=[CommandHandler("add_video", start_add_video)],
        states={
            VIDEO_MODULE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_video_module)],
            VIDEO_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_video_title)],
            VIDEO_FILE: [MessageHandler(filters.ALL & ~filters.COMMAND, receive_video_file)],
        },
        fallbacks=[cancel],
        name="add_video_conversation",
        persistent=False,
    )
    add_quiz = ConversationHandler(
        entry_points=[CommandHandler("add_quiz", start_add_quiz)],
        states={
            QUIZ_MODULE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_quiz_module)],
            QUIZ_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_quiz_title)],
            QUIZ_QUESTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_quiz_question)],
            QUIZ_OPTIONS: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_quiz_options)],
            QUIZ_CORRECT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_quiz_correct)],
        },
        fallbacks=[CommandHandler("done", finish_quiz), cancel],
        name="add_quiz_conversation",
        persistent=False,
    )
    return [new_module, add_video, add_quiz, CommandHandler("summary", summary), CommandHandler("export_scores", export_scores)]
