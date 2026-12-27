"""Lightweight .env loader using only the Python standard library."""

import os
from pathlib import Path

_LOADED = False
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_env():
    """Load key=value pairs from .env files into os.environ (without overwriting)."""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True

    for env_path in (_PROJECT_ROOT / ".env", _PROJECT_ROOT / "backend" / ".env"):
        if not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)
