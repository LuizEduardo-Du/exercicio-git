"""Localiza as pastas do projeto tanto no repositório (backend/app/...) quanto no contêiner (/srv/app/...)."""
from __future__ import annotations

import os
from pathlib import Path


def raiz() -> Path:
    """Pasta que contém `frontend/`. Pode ser forçada com TORRE_RAIZ."""
    if os.environ.get("TORRE_RAIZ"):
        return Path(os.environ["TORRE_RAIZ"])
    for p in Path(__file__).resolve().parents:
        if (p / "frontend").is_dir():
            return p
    return Path(__file__).resolve().parents[2]
