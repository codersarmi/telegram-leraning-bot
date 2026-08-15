"""Student-facing commands and inline-keyboard workflows."""

from __future__ import annotations

import logging
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

from database import Database, DatabaseError
from quiz_engine import QuizValidationError, feedback_text, score_answers

LOGGER = logging.getLogger(__name__)

CB_MENU = "menu"
CB_COURSES = "menu:courses"
CB_PROGRESS = "menu:progress"
CB_MODULE_PREFIX = "module:"
CB_START_PREFIX = "start:"
CB_QUIZ_PREFIX = "quiz:"
CB_ANSWER_PREFIX = "answer:"
CB_SUBMIT_PREFIX = "submit:"
CB_BACK = "back:menu"


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("My Courses", callback_data=CB_COURSES)],
            [InlineKeyboardButton("My Progress", callback_data=CB_PROGRESS)],
        ]
    )


def _module_button(module: dict[str, Any], unlocked: bool) -> InlineKeyboardButton:
    prefix = "▶" if unlocked else "🔒"
    return InlineKeyboardButton(
        f"{prefix} {module['position']}. {module['title']}",
        callback_data=f"{CB_MODULE_PREFIX}{module['id']}",
    )


async def _register_student(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    db: Database = context.application.bot_data["db"]
    db.upsert_student(user)
    db.ensure_first_module_unlocked(user.id)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await _register_student(update, context)
        await update.effective_message.reply_text(
            "Welcome to the e-learning bot. Choose an option below.", reply_markup=main_menu()
        )
    except DatabaseError as exc:
        LOGGER.exception("Student registration failed")
        await update.effective_message.reply_text(f"The course database is temporarily unavailable: {exc}")


async def show_courses(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db: Database = context.application.bot_data["db"]
    try:
        db.upsert_student(user)
        db.ensure_first_module_unlocked(user.id)
        modules = db.list_modules()
        progress = {row["id"]: row for row in db.student_progress(user.id)}
    except DatabaseError as exc:
        await query.edit_message_text(f"Could not load courses: {exc}")
        return
    if not modules:
        await query.edit_message_text("No published modules are available yet.", reply_markup=main_menu())
        return
    rows = []
    for module in modules:
        state = progress.get(module["id"], {})
        rows.append([_module_button(module, bool(state.get("unlocked")))])
    rows.append([InlineKeyboardButton("My Progress", callback_data=CB_PROGRESS)])
    rows.append([InlineKeyboardButton("Main Menu", callback_data=CB_BACK)])
    await query.edit_message_text("Select a module:", reply_markup=InlineKeyboardMarkup(rows))


async def show_module(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    module_id = query.data.removeprefix(CB_MODULE_PREFIX)
    db: Database = context.application.bot_data["db"]
    try:
        module = db.get_module(module_id)
        if not module or not module.get("is_published"):
            await query.edit_message_text("That module is no longer available.", reply_markup=main_menu())
            return
        unlocked = db.is_module_unlocked(update.effective_user.id, module)
        lessons = db.list_lessons(module_id)
        quiz, questions = db.get_quiz_for_module(module_id)
    except DatabaseError as exc:
        await query.edit_message_text(f"Could not load module: {exc}")
        return
    if not unlocked:
        await query.edit_message_text(
            "This module is locked. Pass the previous module's quiz to unlock it.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back to Courses", callback_data=CB_COURSES)]]),
        )
        return
    lines = [f"Module {module['position']}: {module['title']}", "", module.get("description") or ""]
    lines.append(f"\nLessons: {len(lessons)}")
    lines.append("Quiz: ready" if quiz and questions else "Quiz: not configured yet")
    buttons: list[list[InlineKeyboardButton]] = []
    if lessons:
        buttons.append([InlineKeyboardButton("Start Module", callback_data=f"{CB_START_PREFIX}{module_id}")])
    if quiz and questions:
        buttons.append([InlineKeyboardButton("Take Module Quiz", callback_data=f"{CB_QUIZ_PREFIX}{module_id}")])
    buttons.append([InlineKeyboardButton("Back to Courses", callback_data=CB_COURSES)])
    await query.edit_message_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


async def send_module_videos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    module_id = query.data.removeprefix(CB_START_PREFIX)
    db: Database = context.application.bot_data["db"]
    try:
        module = db.get_module(module_id)
        if not module or not db.is_module_unlocked(update.effective_user.id, module):
            await query.edit_message_text("This module is locked or unavailable.", reply_markup=main_menu())
            return
        lessons = db.list_lessons(module_id)
        quiz, questions = db.get_quiz_for_module(module_id)
    except DatabaseError as exc:
        await query.edit_message_text(f"Could not load lessons: {exc}")
        return
    if not lessons:
        await query.edit_message_text("This module has no videos yet.", reply_markup=main_menu())
        return

    await query.edit_message_text(f"Sending {len(lessons)} lesson video(s) for {module['title']}...")
    for lesson in lessons:
        caption = f"Lesson {lesson['position']}: {lesson['title']}"
        if lesson.get("media_type", "video") == "document":
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=lesson["telegram_file_id"],
                caption=caption,
            )
        else:
            await context.bot.send_video(
                chat_id=update.effective_chat.id,
                video=lesson["telegram_file_id"],
                caption=caption,
                supports_streaming=True,
            )
    db.record_video_sent(update.effective_user.id, module_id)
    buttons: list[list[InlineKeyboardButton]] = []
    if quiz and questions:
        buttons.append([InlineKeyboardButton("Take Module Quiz", callback_data=f"{CB_QUIZ_PREFIX}{module_id}")])
    buttons.append([InlineKeyboardButton("Back to Module", callback_data=f"{CB_MODULE_PREFIX}{module_id}")])
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="You have reached the end of the recorded lessons.",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


def _question_keyboard(module_id: str, question_index: int, question: dict[str, Any]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"{index + 1}. {option}",
                    callback_data=f"{CB_ANSWER_PREFIX}{module_id}:{question_index}:{index}",
                )
            ]
            for index, option in enumerate(question["options"])
        ]
    )


async def start_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    module_id = query.data.removeprefix(CB_QUIZ_PREFIX)
    db: Database = context.application.bot_data["db"]
    try:
        module = db.get_module(module_id)
        if not module or not db.is_module_unlocked(update.effective_user.id, module):
            await query.edit_message_text("This module is locked or unavailable.", reply_markup=main_menu())
            return
        quiz, questions = db.get_quiz_for_module(module_id)
    except DatabaseError as exc:
        await query.edit_message_text(f"Could not load the quiz: {exc}")
        return
    if not quiz or not questions:
        await query.edit_message_text("This module does not have a ready quiz yet.", reply_markup=main_menu())
        return
    context.user_data["quiz_session"] = {
        "module_id": module_id,
        "quiz_id": quiz["id"],
        "questions": questions,
        "answers": {},
        "index": 0,
        "passing_score_percent": int(quiz["passing_score_percent"]),
    }
    await _show_question(query, context, 0)


async def _show_question(query: Any, context: ContextTypes.DEFAULT_TYPE, index: int) -> None:
    session = context.user_data.get("quiz_session")
    if not session:
        await query.edit_message_text("This quiz session has expired. Start it again from the module page.")
        return
    session["index"] = index
    question = session["questions"][index]
    text = (
        f"Question {index + 1}/{len(session['questions'])}\n\n"
        f"{question['question_text']}"
    )
    await query.edit_message_text(text, reply_markup=_question_keyboard(session["module_id"], index, question))


async def answer_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    session = context.user_data.get("quiz_session")
    if not session:
        await query.answer("This quiz session expired. Start again.", show_alert=True)
        return
    try:
        _, payload = query.data.split(":", 1)
        module_id, index_raw, option_raw = payload.split(":")
        index = int(index_raw)
        option_index = int(option_raw)
    except (ValueError, AttributeError):
        await query.answer("Invalid quiz answer.", show_alert=True)
        return
    if module_id != session["module_id"] or index != session["index"]:
        await query.answer("That question is no longer active.", show_alert=True)
        return
    question = session["questions"][index]
    if not 0 <= option_index < len(question["options"]):
        await query.answer("Invalid option.", show_alert=True)
        return
    session["answers"][str(question["id"])] = option_index
    await query.answer("Answer saved.")
    if index + 1 < len(session["questions"]):
        await _show_question(query, context, index + 1)
        return
    await query.edit_message_text(
        "All questions answered. Submit your quiz for instant scoring.",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Submit Quiz", callback_data=f"{CB_SUBMIT_PREFIX}{session['module_id']}")]]
        ),
    )


async def submit_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    session = context.user_data.get("quiz_session")
    if not session:
        await query.answer("This quiz session expired. Start again.", show_alert=True)
        return
    module_id = query.data.removeprefix(CB_SUBMIT_PREFIX)
    if module_id != session["module_id"]:
        await query.answer("This quiz is no longer active.", show_alert=True)
        return
    try:
        score = score_answers(
            session["questions"],
            session["answers"],
            session["passing_score_percent"],
        )
        context.application.bot_data["db"].record_attempt(
            telegram_user_id=update.effective_user.id,
            module_id=module_id,
            score=score.correct,
            total=score.total,
            percentage=score.percentage,
            answers=session["answers"],
            passed=score.passed,
        )
        text = feedback_text(session["questions"], session["answers"], score)
    except (QuizValidationError, DatabaseError) as exc:
        await query.edit_message_text(f"Could not submit the quiz: {exc}")
        return
    finally:
        context.user_data.pop("quiz_session", None)
    await query.answer()
    buttons = [[InlineKeyboardButton("My Progress", callback_data=CB_PROGRESS)]]
    if score.passed:
        buttons.append([InlineKeyboardButton("Next Module", callback_data=CB_COURSES)])
    else:
        buttons.append([InlineKeyboardButton("Try Again", callback_data=f"{CB_QUIZ_PREFIX}{module_id}")])
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons))


async def show_progress(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db: Database = context.application.bot_data["db"]
    try:
        await _register_student(update, context)
        rows = db.student_progress(update.effective_user.id)
    except DatabaseError as exc:
        await query.edit_message_text(f"Could not load progress: {exc}")
        return
    if not rows:
        await query.edit_message_text("No modules are published yet.", reply_markup=main_menu())
        return
    lines = ["My progress", ""]
    for module in rows:
        progress = module.get("progress") or {}
        if progress.get("completed_at"):
            status = f"Completed; best score {float(progress.get('best_score_percent') or 0):.0f}%"
        elif module.get("unlocked"):
            status = "Unlocked"
        else:
            status = "Locked"
        lines.append(f"{module['position']}. {module['title']} — {status}")
    await query.edit_message_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("My Courses", callback_data=CB_COURSES)],
                [InlineKeyboardButton("Main Menu", callback_data=CB_BACK)],
            ]
        ),
    )


async def back_to_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Choose an option:", reply_markup=main_menu())


async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route inline callback data to small, independently testable handlers."""

    data = update.callback_query.data if update.callback_query else ""
    if data == CB_COURSES:
        await show_courses(update, context)
    elif data == CB_PROGRESS:
        await show_progress(update, context)
    elif data == CB_BACK:
        await back_to_menu(update, context)
    elif data.startswith(CB_MODULE_PREFIX):
        await show_module(update, context)
    elif data.startswith(CB_START_PREFIX):
        await send_module_videos(update, context)
    elif data.startswith(CB_QUIZ_PREFIX):
        await start_quiz(update, context)
    elif data.startswith(CB_ANSWER_PREFIX):
        await answer_question(update, context)
    elif data.startswith(CB_SUBMIT_PREFIX):
        await submit_quiz(update, context)
    else:
        await update.callback_query.answer("Unknown action.", show_alert=True)


def build_student_handlers() -> list[Any]:
    return [
        CommandHandler("start", start),
        CallbackQueryHandler(callback_router),
    ]
