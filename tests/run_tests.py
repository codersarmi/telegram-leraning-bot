from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quiz_engine import QuizValidationError, feedback_text, parse_options, score_answers, validate_question


def run() -> None:
    quiz_questions = [
        {"id": "q1", "question_text": "2 + 2?", "options": ["3", "4", "5"], "correct_option": 1},
        {"id": "q2", "question_text": "Primary color?", "options": ["Red", "Black"], "correct_option": 0},
    ]
    result = score_answers(quiz_questions, {"q1": 1, "q2": 0}, 70)
    assert (result.correct, result.total, result.percentage, result.passed) == (2, 2, 100, True)
    result = score_answers(quiz_questions, {"q1": 0}, 70)
    assert result.passed is False
    assert "Not answered" in feedback_text(quiz_questions, {"q1": 0}, result)
    try:
        validate_question("Question", ["A", "B"], 2)
    except QuizValidationError:
        pass
    else:
        raise AssertionError("Invalid correct option was accepted")
    assert parse_options("1. Alpha\n2. Beta\n\n3. Gamma") == ["Alpha", "Beta", "Gamma"]
    print("quiz engine tests: ok")


if __name__ == "__main__":
    run()
