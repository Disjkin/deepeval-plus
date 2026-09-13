from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..config import default_env_path, read_env_file, secret_env_name, write_env_value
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
    base_url_configured: bool = False
    base_url_masked: str | None = None


class SecretStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, str]:
        values = read_env_file(self.path)
        return {
            key: values[env_name]
            for key in self._known_keys(values)
            if (env_name := secret_env_name(key)) in values
        }

    @staticmethod
    def _known_keys(values: dict[str, str]) -> set[str]:
        keys = set()
        for name in values:
            if name == "DOUBAO_SEARCH_API_KEY":
                keys.add("doubao_search_api_key")
            elif name == "BROWSER_AGENT_API_KEY":
                keys.add("browser_agent_api_key")
            elif name == "GLM_OCR_API_KEY":
                keys.add("glm_ocr_api_key")
            elif name.startswith("EVAL_PROFILE_") and name.endswith("_API_KEY"):
                keys.add(name[len("EVAL_"):-len("_API_KEY")].lower())
            elif name.startswith("EVAL_SECRET_"):
                keys.add(name[len("EVAL_SECRET_"):].lower())
        return keys

    def get(self, key: str) -> str | None:
        env_name = secret_env_name(key)
        return os.getenv(env_name) or read_env_file(self.path).get(env_name)

    def set(self, key: str, value: str | None) -> None:
        env_name = secret_env_name(key)
        write_env_value(self.path, env_name, value)
        if value:
            os.environ[env_name] = value
        else:
            os.environ.pop(env_name, None)

    def migrate_json(self, legacy_path: str | Path) -> None:
        legacy = Path(legacy_path)
        if not legacy.exists():
            return
        try:
            import json
            value = json.loads(legacy.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(value, dict):
            return
        env_values = read_env_file(self.path)
        for key, secret in value.items():
            if isinstance(secret, str) and secret and secret_env_name(str(key)) not in env_values:
                self.set(str(key), secret)
                env_values[secret_env_name(str(key))] = secret

    def mask(self, key: str) -> tuple[bool, str | None]:
        value = self.get(key)
        if not value:
            return False, None
        return True, f"{value[:3]}***{value[-2:]}" if len(value) >= 6 else "***"


class ProfileStore:
    def __init__(self, db_path: str | Path, secrets_path: str | Path | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.secrets = SecretStore(secrets_path or default_env_path(self.db_path))
        self.secrets.migrate_json(self.db_path.with_name("secrets.json"))
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS service_profiles (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
        self._migrate_base_urls_to_env()

    def _connect(self):
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    @staticmethod
    def _profile_base_url_env_name(profile_id: str) -> str:
        return secret_env_name(profile_id).removesuffix("_API_KEY") + "_BASE_URL"

    @staticmethod
    def _mask_url(value: str | None) -> str | None:
        if not value:
            return None
        if "://" in value:
            return f"{value.split('://', 1)[0]}://***"
        return "***"

    def _get_env_value(self, name: str) -> str | None:
        return os.getenv(name) or read_env_file(self.secrets.path).get(name)

    def _set_env_value(self, name: str, value: str | None) -> None:
        write_env_value(self.secrets.path, name, value)
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)

    def base_url(self, profile_id: str) -> str | None:
        value = self._get_env_value(self._profile_base_url_env_name(profile_id))
        if value:
            return value
        profile = self.get(profile_id)
        return profile.base_url if profile and profile.base_url else None

    def base_url_status(self, profile_id: str) -> tuple[bool, str | None]:
        value = self.base_url(profile_id)
        return bool(value), self._mask_url(value)

    def _migrate_base_urls_to_env(self) -> None:
        with self._connect() as db:
            rows = db.execute("SELECT id, payload FROM service_profiles").fetchall()
            for row in rows:
                profile = ServiceProfile.model_validate_json(row["payload"])
                if not profile.base_url:
                    continue
                env_name = self._profile_base_url_env_name(profile.id)
                if not self._get_env_value(env_name):
                    self._set_env_value(env_name, profile.base_url)
                sanitized = profile.model_copy(update={"base_url": ""})
                db.execute(
                    "UPDATE service_profiles SET payload = ?, updated_at = ? WHERE id = ?",
                    (sanitized.model_dump_json(), sanitized.updated_at.isoformat(), sanitized.id),
                )

    def save(self, profile: ServiceProfile, api_key: str | None = None) -> ServiceProfile:
        base_url = profile.base_url.strip() if profile.base_url else ""
        stored_profile = profile.model_copy(update={"base_url": ""})
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO service_profiles(id, payload, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (stored_profile.id, stored_profile.model_dump_json(), stored_profile.created_at.isoformat(), stored_profile.updated_at.isoformat()),
            )
        if base_url:
            self._set_env_value(self._profile_base_url_env_name(profile.id), base_url)
        if api_key is not None:
            self.secrets.set(profile.id, api_key)
        return stored_profile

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
            base_configured, base_masked = self.base_url_status(profile.id)
            public_profile = profile.model_copy(update={"base_url": self.base_url(profile.id) or ""})
            values.append(ProfilePublic(**public_profile.model_dump(), api_key_configured=configured, api_key_masked=masked, base_url_configured=base_configured, base_url_masked=base_masked))
        return values

    def public(self, profile: ServiceProfile) -> ProfilePublic:
        configured, masked = self.secrets.mask(profile.id)
        public_profile = profile.model_copy(update={"base_url": self.base_url(profile.id) or profile.base_url or ""})
        base_configured, base_masked = self.base_url_status(profile.id)
        return ProfilePublic(**public_profile.model_dump(), api_key_configured=configured, api_key_masked=masked, base_url_configured=base_configured, base_url_masked=base_masked)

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
