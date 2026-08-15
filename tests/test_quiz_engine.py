from quiz_engine import QuizValidationError, feedback_text, parse_options, score_answers, validate_question


def questions():
    return [
        {
            "id": "q1",
            "question_text": "2 + 2?",
            "options": ["3", "4", "5"],
            "correct_option": 1,
        },
        {
            "id": "q2",
            "question_text": "Primary color?",
            "options": ["Red", "Black"],
            "correct_option": 0,
        },
    ]


def test_score_passes_and_rounds():
    result = score_answers(questions(), {"q1": 1, "q2": 0}, 70)
    assert result.correct == 2
    assert result.total == 2
    assert result.percentage == 100
    assert result.passed is True


def test_score_fails_with_unanswered_question():
    result = score_answers(questions(), {"q1": 0}, 70)
    assert result.correct == 0
    assert result.percentage == 0
    assert result.passed is False
    assert "Not answered" in feedback_text(questions(), {"q1": 0}, result)


def test_question_validation_rejects_out_of_range_answer():
    try:
        validate_question("Question", ["A", "B"], 2)
    except QuizValidationError:
        pass
    else:
        raise AssertionError("Expected invalid correct option to be rejected")


def test_parse_options_removes_numbered_prefixes():
    assert parse_options("1. Alpha\n2. Beta\n\n3. Gamma") == ["Alpha", "Beta", "Gamma"]
