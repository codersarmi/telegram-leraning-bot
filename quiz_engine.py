"""Quiz parsing, validation, scoring, and feedback helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class QuizValidationError(ValueError):
    """Raised when an administrator provides invalid quiz content."""


@dataclass(frozen=True)
class Score:
    correct: int
    total: int
    percentage: float
    passed: bool


def validate_question(question_text: str, options: list[str], correct_option: int) -> None:
    if not question_text.strip():
        raise QuizValidationError("Question text cannot be empty")
    if not 2 <= len(options) <= 6:
        raise QuizValidationError("Each question must have between 2 and 6 options")
    if any(not option.strip() for option in options):
        raise QuizValidationError("Options cannot be empty")
    if not 0 <= correct_option < len(options):
        raise QuizValidationError("Correct option is outside the options list")


def score_answers(
    questions: list[dict[str, Any]],
    answers: dict[str, int],
    passing_score_percent: int,
) -> Score:
    if not questions:
        raise QuizValidationError("This quiz has no questions")
    correct = 0
    for question in questions:
        question_id = str(question["id"])
        if answers.get(question_id) == int(question["correct_option"]):
            correct += 1
    total = len(questions)
    percentage = round(correct * 100 / total, 2)
    return Score(
        correct=correct,
        total=total,
        percentage=percentage,
        passed=percentage >= passing_score_percent,
    )


def feedback_text(
    questions: list[dict[str, Any]],
    answers: dict[str, int],
    score: Score,
) -> str:
    lines = [
        "Quiz result",
        "",
        f"Score: {score.correct}/{score.total} ({score.percentage:.1f}%)",
        "Status: " + ("PASSED" if score.passed else "NOT PASSED"),
        "",
        "Answer review:",
    ]
    for number, question in enumerate(questions, start=1):
        selected = answers.get(str(question["id"]))
        correct = int(question["correct_option"])
        if selected is None:
            status = "Not answered"
        elif selected == correct:
            status = "Correct"
        else:
            status = "Incorrect"
        correct_label = str(question["options"][correct])
        lines.append(f"{number}. {status}. Correct answer: {correct_label}")
    return "\n".join(lines)


def parse_options(raw: str) -> list[str]:
    """Parse one option per line, stripping optional A/B/C prefixes."""

    options: list[str] = []
    for line in raw.splitlines():
        text = line.strip()
        if not text:
            continue
        if len(text) >= 3 and text[0].isalnum() and text[1] in ".):" and text[2] == " ":
            text = text[3:].strip()
        options.append(text)
    return options
