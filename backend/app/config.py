from __future__ import annotations

import json
import os
import re
from pathlib import Path


def default_env_path(db_path: str | Path | None = None) -> Path:
    configured = os.getenv("EVAL_ENV_FILE")
    if configured:
        return Path(configured)
    if db_path is None:
        return Path(".env")
    database = Path(db_path)
    if database.parent.name == ".local":
        return database.parent.parent / ".env"
    return database.parent / ".env"


def read_env_file(path: str | Path) -> dict[str, str]:
    env_path = Path(path)
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if value.startswith("export "):
            value = value[7:].lstrip()
        if "=" not in value:
            continue
        name, raw = value.split("=", 1)
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
            try:
                raw = json.loads(raw) if raw[0] == '"' else raw[1:-1].replace("\\'", "'")
            except json.JSONDecodeError:
                raw = raw[1:-1]
        values[name] = raw
    return values


def load_env_file(path: str | Path | None = None) -> dict[str, str]:
    values = read_env_file(path or default_env_path())
    for name, value in values.items():
        os.environ.setdefault(name, value)
    return values


def secret_env_name(key: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_]", "_", key).upper()
    if normalized == "DOUBAO_SEARCH_API_KEY":
        return normalized
    if normalized == "BROWSER_AGENT_API_KEY":
        return normalized
    if normalized == "GLM_OCR_API_KEY":
        return normalized
    if normalized.startswith("PROFILE_"):
        return f"EVAL_{normalized}_API_KEY"
    return f"EVAL_SECRET_{normalized}"


def write_env_value(path: str | Path, name: str, value: str | None) -> None:
    env_path = Path(path)
    env_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(name)}\s*=")
    replacement = f"{name}={json.dumps(value, ensure_ascii=False)}" if value else None
    found = False
    output: list[str] = []
    for line in lines:
        if pattern.match(line):
            found = True
            if replacement is not None:
                output.append(replacement)
            continue
        output.append(line)
    if replacement is not None and not found:
        if output and output[-1].strip():
            output.append("")
        output.append(replacement)
    temporary = env_path.with_suffix(env_path.suffix + ".tmp")
    temporary.write_text("\n".join(output).rstrip() + ("\n" if output else ""), encoding="utf-8")
    try:
        temporary.chmod(0o600)
    except OSError:
        pass
    temporary.replace(env_path)
    try:
        env_path.chmod(0o600)
    except OSError:
        pass
