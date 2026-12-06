from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from datetime import datetime, time, timezone, timedelta
from pathlib import Path

BEIJING_TZ = timezone(timedelta(hours=8))
SCHOOL_RULES_URL = "https://tyxy.njtech.edu.cn/info/1175/11829.htm"


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_float(raw: str | None, default: float, *, minimum: float | None = None) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    if minimum is not None and value < minimum:
        return minimum
    return value


def _parse_int(raw: str | None, default: int, *, minimum: int | None = None) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    if minimum is not None and value < minimum:
        return minimum
    return value


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE lines from .env without overriding existing env vars."""
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _load_or_create_secret_key(data_dir: Path) -> str:
    env_key = os.environ.get("CG_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / ".secret_key"
    if key_file.is_file():
        existing = key_file.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    return generated


@dataclass(frozen=True)
class AppConfig:
    host: str
    port: int
    secret_key: str
    db_path: Path
    provider_name: str
    enforce_schedule: bool
    time_scale: float
    max_daily_valid: int
    captcha_mode: str  # "auto" | "always" | "off"
    review_delay_sec: float
    strict_demo_users: bool
    activity_start: str
    activity_end: str
    daily_start: time = time(6, 0)
    daily_end: time = time(22, 30)
    diagnostics_retention_days: int = 180
    preview_ttl_sec: int = 900
    school_rules_url: str = SCHOOL_RULES_URL

    @classmethod
    def from_env(cls, base_dir: Path | None = None, overrides: dict | None = None) -> "AppConfig":
        root = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent
        load_dotenv(root / ".env")
        ov = overrides or {}

        raw_db = ov.get("db_path") or os.environ.get("CG_DB_PATH") or "data/cgapi.db"
        db_path = Path(raw_db)
        if not db_path.is_absolute():
            db_path = root / db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)

        captcha_mode = str(ov.get("captcha_mode") or os.environ.get("CG_CAPTCHA_MODE") or "auto").strip().lower()
        if captcha_mode not in {"auto", "always", "off"}:
            captcha_mode = "auto"

        secret_key = str(ov.get("secret_key") or _load_or_create_secret_key(db_path.parent))

        return cls(
            host=str(ov.get("host") or os.environ.get("CG_HOST") or "127.0.0.1"),
            port=int(ov.get("port") if "port" in ov else _parse_int(os.environ.get("CG_PORT"), 5000, minimum=1)),
            secret_key=secret_key,
            db_path=db_path,
            provider_name=str(ov.get("provider_name") or os.environ.get("CG_PROVIDER") or "local").strip().lower(),
            enforce_schedule=(
                bool(ov["enforce_schedule"])
                if "enforce_schedule" in ov
                else _parse_bool(os.environ.get("CG_ENFORCE_SCHEDULE"), True)
            ),
            time_scale=float(
                ov["time_scale"]
                if "time_scale" in ov
                else _parse_float(os.environ.get("CG_TIME_SCALE"), 1.0, minimum=0.01)
            ),
            max_daily_valid=int(
                ov["max_daily_valid"]
                if "max_daily_valid" in ov
                else _parse_int(os.environ.get("CG_MAX_DAILY_VALID"), 1, minimum=1)
            ),
            captcha_mode=captcha_mode,
            review_delay_sec=float(
                ov["review_delay_sec"]
                if "review_delay_sec" in ov
                else _parse_float(os.environ.get("CG_REVIEW_DELAY_SEC"), 15.0, minimum=0.05)
            ),
            strict_demo_users=(
                bool(ov["strict_demo_users"])
                if "strict_demo_users" in ov
                else _parse_bool(os.environ.get("CG_STRICT_DEMO_USERS"), False)
            ),
            activity_start=str(ov.get("activity_start") or os.environ.get("CG_ACTIVITY_START") or "2026-09-14"),
            activity_end=str(ov.get("activity_end") or os.environ.get("CG_ACTIVITY_END") or "2026-12-20"),
        )


def beijing_now(ts: float | None = None) -> datetime:
    if ts is None:
        return datetime.now(BEIJING_TZ)
    return datetime.fromtimestamp(ts, BEIJING_TZ)
