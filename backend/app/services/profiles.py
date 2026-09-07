from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..domain.models import new_id


class ProfileRole(StrEnum):
    PRECHECK = "precheck"
    EXECUTOR = "executor"
    FINDER = "finder"
    GENERIC = "generic"


class ServiceProfile(BaseModel):
    id: str = Field(default_factory=lambda: new_id("profile"))
    name: str = Field(min_length=1, max_length=120)
    role: ProfileRole = ProfileRole.GENERIC
    protocol: str = "chat_completions"
    base_url: str
    request_path: str = "chat/completions"
    model: str
    timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_retries: int = Field(default=2, ge=0, le=5)
    temperature: float | None = None
    max_output_tokens: int = Field(default=6000, ge=1, le=100000)
    structured_output_mode: str = "auto"
    reasoning_effort: str | None = "low"
    extra_body: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    role: ProfileRole = ProfileRole.GENERIC
    protocol: str = "chat_completions"
    base_url: str
    request_path: str = "chat/completions"
    model: str
    api_key: str | None = None
    timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_retries: int = Field(default=2, ge=0, le=5)
    temperature: float | None = None
    max_output_tokens: int = Field(default=6000, ge=1, le=100000)
    structured_output_mode: str = "auto"
    reasoning_effort: str | None = "low"
    extra_body: dict[str, Any] = Field(default_factory=dict)


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    role: ProfileRole | None = None
    protocol: str | None = None
    base_url: str | None = None
    request_path: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    temperature: float | None = None
    max_output_tokens: int | None = Field(default=None, ge=1, le=100000)
    structured_output_mode: str | None = None
    reasoning_effort: str | None = None
    extra_body: dict[str, Any] | None = None


class ProfilePublic(ServiceProfile):
    api_key_configured: bool = False
    api_key_masked: str | None = None


class SecretStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def get(self, key: str) -> str | None:
        return self._read().get(key)

    def set(self, key: str, value: str | None) -> None:
        secrets = self._read()
        if value:
            secrets[key] = value
        else:
            secrets.pop(key, None)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(secrets, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            temporary.chmod(0o600)
        except OSError:
            pass
        temporary.replace(self.path)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def mask(self, key: str) -> tuple[bool, str | None]:
        value = self.get(key)
        if not value:
            return False, None
        return True, f"{value[:3]}***{value[-2:]}" if len(value) >= 6 else "***"


class ProfileStore:
    def __init__(self, db_path: str | Path, secrets_path: str | Path | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.secrets = SecretStore(secrets_path or self.db_path.with_name("secrets.json"))
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS service_profiles (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")

    def _connect(self):
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    def save(self, profile: ServiceProfile, api_key: str | None = None) -> ServiceProfile:
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO service_profiles(id, payload, created_at, updated_at) VALUES (?, ?, ?, ?)", (profile.id, profile.model_dump_json(), profile.created_at.isoformat(), profile.updated_at.isoformat()))
        if api_key is not None:
            self.secrets.set(profile.id, api_key)
        return profile

    def get(self, profile_id: str) -> ServiceProfile | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM service_profiles WHERE id = ?", (profile_id,)).fetchone()
        return ServiceProfile.model_validate_json(row["payload"]) if row else None

    def list(self) -> list[ProfilePublic]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM service_profiles ORDER BY updated_at DESC").fetchall()
        values = []
        for row in rows:
            profile = ServiceProfile.model_validate_json(row["payload"])
            configured, masked = self.secrets.mask(profile.id)
            values.append(ProfilePublic(**profile.model_dump(), api_key_configured=configured, api_key_masked=masked))
        return values

    def public(self, profile: ServiceProfile) -> ProfilePublic:
        configured, masked = self.secrets.mask(profile.id)
        return ProfilePublic(**profile.model_dump(), api_key_configured=configured, api_key_masked=masked)

    def secret(self, profile_id: str) -> str | None:
        return self.secrets.get(profile_id)

    def secret_key(self, key: str) -> str | None:
        return self.secrets.get(key)

    def save_secret(self, key: str, value: str | None) -> None:
        self.secrets.set(key, value)

    def update(self, profile_id: str, patch: ProfilePatch) -> ServiceProfile | None:
        current = self.get(profile_id)
        if not current:
            return None
        values = current.model_dump()
        patch_values = patch.model_dump(exclude_unset=True)
        api_key = patch_values.pop("api_key", None) if "api_key" in patch_values else None
        values.update({key: value for key, value in patch_values.items() if value is not None})
        values["updated_at"] = datetime.now(timezone.utc)
        updated = ServiceProfile.model_validate(values)
        self.save(updated, api_key=api_key) if "api_key" in patch.model_fields_set else self.save(updated)
        return updated
