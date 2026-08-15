"""Database access layer.

All Supabase calls live here so Telegram handlers remain focused on user
experience and state transitions. The adapter uses the server-side service
role key and therefore must never be imported into untrusted client code.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterable

from supabase import Client, create_client

from config import Settings

LOGGER = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    """Raised when a database operation cannot be completed."""


class Database:
    """Small repository around the Supabase Python client."""

    def __init__(self, settings: Settings) -> None:
        self.client: Client = create_client(settings.supabase_url, settings.supabase_key)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _rows(response: Any) -> list[dict[str, Any]]:
        data = getattr(response, "data", None)
        if data is None:
            return []
        if isinstance(data, list):
            return data
        return [data]

    def _execute(self, query: Any) -> list[dict[str, Any]]:
        try:
            return self._rows(query.execute())
        except Exception as exc:  # Supabase exceptions vary by client version.
            LOGGER.exception("Supabase query failed")
            raise DatabaseError("The database operation failed") from exc

    def _fetch_all(self, table: str, columns: str = "*", page_size: int = 1000) -> list[dict[str, Any]]:
        """Fetch all rows in pages instead of assuming the API limit is unlimited."""

        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = self._execute(
                self.client.table(table)
                .select(columns)
                .range(offset, offset + page_size - 1)
            )
            rows.extend(page)
            if len(page) < page_size:
                return rows
            offset += page_size

    def upsert_student(self, user: Any) -> dict[str, Any]:
        """Create or refresh a student record from a Telegram user."""

        row = {
            "telegram_user_id": user.id,
            "username": user.username,
            "first_name": user.first_name or "",
            "last_name": user.last_name or "",
            "last_seen_at": self._now_iso(),
        }
        rows = self._execute(
            self.client.table("students").upsert(row, on_conflict="telegram_user_id").select("*")
        )
        if not rows:
            raise DatabaseError("Student record was not returned after upsert")
        return rows[0]

    def list_modules(self, published_only: bool = True) -> list[dict[str, Any]]:
        query = self.client.table("modules").select("*").order("position")
        if published_only:
            query = query.eq("is_published", True)
        return self._execute(query)

    def get_module(self, module_id: str) -> dict[str, Any] | None:
        rows = self._execute(self.client.table("modules").select("*").eq("id", module_id).limit(1))
        return rows[0] if rows else None

    def get_module_by_position(self, position: int) -> dict[str, Any] | None:
        rows = self._execute(
            self.client.table("modules")
            .select("*")
            .eq("position", position)
            .eq("is_published", True)
            .limit(1)
        )
        return rows[0] if rows else None

    def create_module(self, title: str, description: str) -> dict[str, Any]:
        existing = self._execute(self.client.table("modules").select("position").order("position", desc=True).limit(1))
        next_position = int(existing[0]["position"]) + 1 if existing else 1
        rows = self._execute(
            self.client.table("modules")
            .insert({"title": title, "description": description, "position": next_position})
            .select("*")
        )
        if not rows:
            raise DatabaseError("Module was not returned after insert")
        return rows[0]

    def add_lesson(
        self,
        module_id: str,
        title: str,
        telegram_file_id: str,
        telegram_message_id: int | None,
        duration_seconds: int | None,
        media_type: str = "video",
    ) -> dict[str, Any]:
        existing = self._execute(
            self.client.table("lessons")
            .select("position")
            .eq("module_id", module_id)
            .order("position", desc=True)
            .limit(1)
        )
        next_position = int(existing[0]["position"]) + 1 if existing else 1
        row = {
            "module_id": module_id,
            "title": title,
            "telegram_file_id": telegram_file_id,
            "telegram_message_id": telegram_message_id,
            "media_type": media_type,
            "duration_seconds": duration_seconds,
            "position": next_position,
        }
        rows = self._execute(self.client.table("lessons").insert(row).select("*"))
        if not rows:
            raise DatabaseError("Lesson was not returned after insert")
        return rows[0]

    def list_lessons(self, module_id: str) -> list[dict[str, Any]]:
        return self._execute(
            self.client.table("lessons")
            .select("*")
            .eq("module_id", module_id)
            .order("position")
        )

    def create_quiz(self, module_id: str, title: str, passing_score_percent: int) -> dict[str, Any]:
        rows = self._execute(
            self.client.table("quizzes")
            .upsert(
                {
                    "module_id": module_id,
                    "title": title,
                    "passing_score_percent": passing_score_percent,
                },
                on_conflict="module_id",
            )
            .select("*")
        )
        if not rows:
            raise DatabaseError("Quiz was not returned after upsert")
        return rows[0]

    def add_question(
        self,
        quiz_id: str,
        question_text: str,
        options: list[str],
        correct_option: int,
    ) -> dict[str, Any]:
        existing = self._execute(
            self.client.table("quiz_questions")
            .select("position")
            .eq("quiz_id", quiz_id)
            .order("position", desc=True)
            .limit(1)
        )
        next_position = int(existing[0]["position"]) + 1 if existing else 1
        rows = self._execute(
            self.client.table("quiz_questions")
            .insert(
                {
                    "quiz_id": quiz_id,
                    "question_text": question_text,
                    "options": options,
                    "correct_option": correct_option,
                    "position": next_position,
                }
            )
            .select("*")
        )
        if not rows:
            raise DatabaseError("Question was not returned after insert")
        return rows[0]

    def get_quiz_for_module(self, module_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        quizzes = self._execute(
            self.client.table("quizzes").select("*").eq("module_id", module_id).limit(1)
        )
        if not quizzes:
            return None, []
        quiz = quizzes[0]
        questions = self._execute(
            self.client.table("quiz_questions")
            .select("*")
            .eq("quiz_id", quiz["id"])
            .order("position")
        )
        return quiz, questions

    def get_progress_rows(self, telegram_user_id: int) -> list[dict[str, Any]]:
        return self._execute(
            self.client.table("module_progress")
            .select("*")
            .eq("telegram_user_id", telegram_user_id)
        )

    def _get_progress(self, telegram_user_id: int, module_id: str) -> dict[str, Any] | None:
        rows = self._execute(
            self.client.table("module_progress")
            .select("*")
            .eq("telegram_user_id", telegram_user_id)
            .eq("module_id", module_id)
            .limit(1)
        )
        return rows[0] if rows else None

    def ensure_first_module_unlocked(self, telegram_user_id: int) -> None:
        first = self.get_module_by_position(1)
        if not first:
            return
        self._execute(
            self.client.table("module_progress").upsert(
                {
                    "telegram_user_id": telegram_user_id,
                    "module_id": first["id"],
                    "unlocked_at": self._now_iso(),
                },
                on_conflict="telegram_user_id,module_id",
            )
        )

    def is_module_unlocked(self, telegram_user_id: int, module: dict[str, Any]) -> bool:
        if int(module["position"]) == 1:
            return True
        previous = self.get_module_by_position(int(module["position"]) - 1)
        if not previous:
            return False
        progress = self._get_progress(telegram_user_id, previous["id"])
        return bool(progress and progress.get("completed_at"))

    def record_video_sent(self, telegram_user_id: int, module_id: str) -> None:
        existing = self._get_progress(telegram_user_id, module_id)
        row = {
            "telegram_user_id": telegram_user_id,
            "module_id": module_id,
            "video_sent_at": self._now_iso(),
            "unlocked_at": (existing or {}).get("unlocked_at") or self._now_iso(),
        }
        self._execute(
            self.client.table("module_progress").upsert(row, on_conflict="telegram_user_id,module_id")
        )

    def record_attempt(
        self,
        telegram_user_id: int,
        module_id: str,
        score: int,
        total: int,
        percentage: float,
        answers: dict[str, int],
        passed: bool,
    ) -> None:
        quiz, _ = self.get_quiz_for_module(module_id)
        if not quiz:
            raise DatabaseError("Cannot record an attempt for a module without a quiz")
        self._execute(
            self.client.table("quiz_attempts").insert(
                {
                    "telegram_user_id": telegram_user_id,
                    "quiz_id": quiz["id"],
                    "score": score,
                    "total": total,
                    "percentage": percentage,
                    "answers": answers,
                }
            )
        )

        current = self._get_progress(telegram_user_id, module_id) or {}
        previous_best = float(current.get("best_score_percent") or 0)
        new_best = max(previous_best, percentage)
        updated: dict[str, Any] = {
            "telegram_user_id": telegram_user_id,
            "module_id": module_id,
            "unlocked_at": current.get("unlocked_at") or self._now_iso(),
            "attempts_count": int(current.get("attempts_count") or 0) + 1,
            "best_score_percent": new_best,
        }
        if passed:
            updated["completed_at"] = current.get("completed_at") or self._now_iso()
        self._execute(
            self.client.table("module_progress").upsert(updated, on_conflict="telegram_user_id,module_id")
        )

        if passed:
            module = self.get_module(module_id)
            if module:
                next_module = self.get_module_by_position(int(module["position"]) + 1)
                if next_module:
                    self._execute(
                        self.client.table("module_progress").upsert(
                            {
                                "telegram_user_id": telegram_user_id,
                                "module_id": next_module["id"],
                                "unlocked_at": self._now_iso(),
                            },
                            on_conflict="telegram_user_id,module_id",
                        )
                    )

    def student_progress(self, telegram_user_id: int) -> list[dict[str, Any]]:
        modules = self.list_modules()
        progress = {row["module_id"]: row for row in self.get_progress_rows(telegram_user_id)}
        result: list[dict[str, Any]] = []
        for module in modules:
            row = dict(module)
            row["progress"] = progress.get(module["id"])
            row["unlocked"] = self.is_module_unlocked(telegram_user_id, module)
            result.append(row)
        return result

    def all_report_data(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "students": self._fetch_all("students"),
            "modules": self._fetch_all("modules", "*"),
            "progress": self._fetch_all("module_progress"),
            "attempts": self._fetch_all("quiz_attempts"),
        }

    def export_score_rows(self) -> list[dict[str, Any]]:
        """Return one row per student/module for CSV export."""

        data = self.all_report_data()
        students = {row["telegram_user_id"]: row for row in data["students"]}
        modules = {row["id"]: row for row in data["modules"]}
        attempts_by_user_module: dict[tuple[int, str], list[dict[str, Any]]] = {}
        quiz_module_by_quiz = {
            row["id"]: row["module_id"]
            for row in self._fetch_all("quizzes", "id,module_id")
        }
        for attempt in data["attempts"]:
            key = (int(attempt["telegram_user_id"]), quiz_module_by_quiz.get(attempt["quiz_id"], ""))
            attempts_by_user_module.setdefault(key, []).append(attempt)

        rows: list[dict[str, Any]] = []
        for progress in data["progress"]:
            user_id = int(progress["telegram_user_id"])
            module_id = progress["module_id"]
            student = students.get(user_id, {})
            module = modules.get(module_id, {})
            attempts = attempts_by_user_module.get((user_id, module_id), [])
            rows.append(
                {
                    "telegram_user_id": user_id,
                    "username": student.get("username") or "",
                    "student_name": " ".join(
                        part for part in [student.get("first_name", ""), student.get("last_name", "")] if part
                    ),
                    "module_position": module.get("position", ""),
                    "module_title": module.get("title", ""),
                    "best_score_percent": progress.get("best_score_percent") or "",
                    "attempts_count": progress.get("attempts_count", 0),
                    "completed_at": progress.get("completed_at") or "",
                    "latest_submitted_at": max(
                        (str(item.get("submitted_at", "")) for item in attempts),
                        default="",
                    ),
                }
            )
        return sorted(rows, key=lambda row: (row["telegram_user_id"], row["module_position"]))

    def summary_text(self) -> str:
        data = self.all_report_data()
        students = data["students"]
        modules = sorted(data["modules"], key=lambda row: int(row["position"]))
        progress = data["progress"]
        attempts = data["attempts"]
        completed = sum(1 for row in progress if row.get("completed_at"))
        average = (
            sum(float(row.get("percentage") or 0) for row in attempts) / len(attempts)
            if attempts
            else 0
        )
        lines = [
            "Teacher summary",
            "",
            f"Registered students: {len(students)}",
            f"Modules published: {len([m for m in modules if m.get('is_published')])}",
            f"Completed module records: {completed}",
            f"Average quiz score: {average:.1f}%",
            "",
            "Per-student breakdown:",
        ]
        by_student: dict[int, list[dict[str, Any]]] = {}
        for row in progress:
            by_student.setdefault(int(row["telegram_user_id"]), []).append(row)
        student_map = {int(row["telegram_user_id"]): row for row in students}
        module_map = {row["id"]: row for row in modules}
        for user_id, student_rows in sorted(by_student.items()):
            student = student_map.get(user_id, {})
            label = student.get("username") or student.get("first_name") or str(user_id)
            complete_count = sum(1 for row in student_rows if row.get("completed_at"))
            scores = [float(row["best_score_percent"]) for row in student_rows if row.get("best_score_percent") is not None]
            detail = ", ".join(
                f"{module_map.get(row['module_id'], {}).get('title', row['module_id'])}: {float(row['best_score_percent']):.0f}%"
                for row in sorted(student_rows, key=lambda item: int(module_map.get(item["module_id"], {}).get("position", 0)))
                if row.get("best_score_percent") is not None
            ) or "no quiz attempts"
            lines.append(f"- {label} ({user_id}): {complete_count}/{len(modules)} completed; {detail}")
        if not by_student:
            lines.append("- No student progress has been recorded yet.")
        return "\n".join(lines)
