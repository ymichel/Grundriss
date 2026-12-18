"""Einstellungen aus Umgebungsvariablen und, für die Entwicklung, aus einer .env im Repository-Wurzelordner."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = Path(os.environ.get("GRUNDRISS_MIGRATIONS_DIR", REPO_ROOT / "db" / "migrations"))


def _read_env_file(path: Path) -> dict[str, str]:
    werte: dict[str, str] = {}
    if not path.exists():
        return werte
    for zeile in path.read_text(encoding="utf-8").splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#") or "=" not in zeile:
            continue
        key, _, value = zeile.partition("=")
        werte[key.strip()] = value.strip().strip('"').strip("'")
    return werte


@dataclass(frozen=True)
class Settings:
    dsn: str
    data_dir: Path


def load_settings() -> Settings:
    # Entwicklung: .env und das vom Container erzeugte config/secrets.env im Repository-Wurzelordner
    env = _read_env_file(REPO_ROOT / ".env")
    env.update(_read_env_file(REPO_ROOT / "config" / "secrets.env"))
    env.update({k: v for k, v in os.environ.items() if k.startswith(("POSTGRES_", "GRUNDRISS_"))})

    dsn = env.get("GRUNDRISS_DSN") or (
        f"postgresql://{env.get('POSTGRES_USER', 'grundriss')}:{env.get('POSTGRES_PASSWORD', '')}"
        f"@{env.get('POSTGRES_HOST', '127.0.0.1')}:{env.get('POSTGRES_PORT', '5432')}/{env.get('POSTGRES_DB', 'grundriss')}"
    )
    data_dir = Path(os.path.expandvars(env.get("GRUNDRISS_DATA_DIR", "~/grundriss-data"))).expanduser()

    if "Mobile Documents" in str(data_dir.resolve()):
        raise SystemExit(
            f"GRUNDRISS_DATA_DIR={data_dir} liegt in iCloud Drive. Rohdaten bitte außerhalb eines "
            "synchronisierten Ordners ablegen."
        )
    return Settings(dsn=dsn, data_dir=data_dir)
