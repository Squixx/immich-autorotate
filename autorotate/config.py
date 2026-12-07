"""Paths and settings. Everything the program writes lives under DATA_DIR."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv()  # a .env in the working directory may override

DATA_DIR = Path(os.environ.get("AUTOROTATE_DATA", PROJECT_ROOT / "data")).resolve()

HOST = "127.0.0.1"
DEFAULT_PORT = 8765

REQUIRED_MAJOR = 3
ALBUM_NAME = os.environ.get("AUTOROTATE_ALBUM", "").strip() or "Auto-rotated"
DEFAULT_THRESHOLD = 0.6
DEFAULT_APPLY_LIMIT = 20
REVIEW_BATCH = 48  # candidates per fetch; the page loads more as you scroll


@dataclass(frozen=True)
class Settings:
    immich_url: str
    api_key: str

    @property
    def api_base(self) -> str:
        return self.immich_url.rstrip("/") + "/api"

    def photo_url(self, asset_id: str) -> str:
        return f"{self.immich_url.rstrip('/')}/photos/{asset_id}"


class ConfigError(RuntimeError):
    pass


def load_settings() -> Settings:
    url = os.environ.get("IMMICH_URL", "").strip()
    key = os.environ.get("IMMICH_API_KEY", "").strip()
    missing = [n for n, v in (("IMMICH_URL", url), ("IMMICH_API_KEY", key)) if not v]
    if missing:
        raise ConfigError(
            f"{', '.join(missing)} not set. Put it in {PROJECT_ROOT / '.env'} (see .env.example)."
        )
    url = url.rstrip("/")
    if url.endswith("/api"):
        url = url[: -len("/api")]
    return Settings(immich_url=url, api_key=key)


def ensure_dirs() -> None:
    (DATA_DIR / "cache" / "view").mkdir(parents=True, exist_ok=True)
