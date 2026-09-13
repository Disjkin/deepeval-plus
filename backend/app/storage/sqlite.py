from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from ..domain.models import CaseSnapshot, Category, ChecklistVersion, Dataset, Run


class SQLiteStore:
    def __init__(self, path: str | Path = ".local/app.db"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _init_db(self) -> None:
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS checklists (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS datasets (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
            """)

    def save_checklist(self, value: ChecklistVersion) -> ChecklistVersion:
        payload = value.model_dump_json()
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO checklists(id, category, content_hash, payload, created_at) VALUES (?, ?, ?, ?, ?)", (value.id, value.category.value, value.content_hash, payload, value.created_at.isoformat()))
        return value

    def get_checklist(self, checklist_id: str) -> ChecklistVersion | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM checklists WHERE id = ?", (checklist_id,)).fetchone()
        return ChecklistVersion.model_validate_json(row["payload"]) if row else None

    def latest_checklists(self) -> dict[Category, ChecklistVersion]:
        with self._connect() as db:
            rows = db.execute("SELECT category, payload FROM checklists ORDER BY created_at DESC").fetchall()
        result: dict[Category, ChecklistVersion] = {}
        for row in rows:
            category = Category(row["category"])
            result.setdefault(category, ChecklistVersion.model_validate_json(row["payload"]))
        return result

    def list_checklists(self) -> list[ChecklistVersion]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM checklists ORDER BY created_at DESC").fetchall()
        return [ChecklistVersion.model_validate_json(row["payload"]) for row in rows]

    def delete_checklist(self, checklist_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute("DELETE FROM checklists WHERE id = ?", (checklist_id,))
        return cursor.rowcount > 0

    def save_dataset(self, value: Dataset) -> Dataset:
        payload = value.model_dump_json()
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO datasets(id, payload, created_at) VALUES (?, ?, ?)", (value.id, payload, value.created_at.isoformat()))
        return value

    def get_dataset(self, dataset_id: str) -> Dataset | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        return Dataset.model_validate_json(row["payload"]) if row else None

    def list_datasets(self) -> list[Dataset]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM datasets ORDER BY created_at DESC").fetchall()
        return [Dataset.model_validate_json(row["payload"]) for row in rows]

    def delete_dataset(self, dataset_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
        return cursor.rowcount > 0

    def save_run(self, value: Run) -> Run:
        payload = value.model_dump_json()
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO runs(id, status, payload, created_at, updated_at) VALUES (?, ?, ?, ?, datetime('now'))", (value.id, value.status.value, payload, value.created_at.isoformat()))
        return value

    def get_run(self, run_id: str) -> Run | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM runs WHERE id = ?", (run_id,)).fetchone()
        return Run.model_validate_json(row["payload"]) if row else None

    def list_runs(self) -> list[Run]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM runs ORDER BY created_at DESC").fetchall()
        return [Run.model_validate_json(row["payload"]) for row in rows]

