"""Executor simples de migrações SQL versionadas (backend/migrations/sql/NNNN_*.sql)."""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg

DIR = Path(__file__).resolve().parents[2] / "migrations" / "sql"


def migrar(dsn_admin: str) -> list[str]:
    aplicadas: list[str] = []
    with psycopg.connect(dsn_admin, autocommit=True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migracao (arquivo text PRIMARY KEY, aplicada_em timestamptz NOT NULL DEFAULT now())")
        feitas = {r[0] for r in c.execute("SELECT arquivo FROM schema_migracao")}
        for f in sorted(DIR.glob("[0-9]*.sql")):
            if f.name in feitas:
                continue
            with c.transaction():
                c.execute(f.read_text())
                c.execute("INSERT INTO schema_migracao (arquivo) VALUES (%s)", (f.name,))
            aplicadas.append(f.name)
    return aplicadas


if __name__ == "__main__":
    from ..config import settings
    print("aplicadas:", migrar(sys.argv[1] if len(sys.argv) > 1 else settings().db_dsn_admin) or "nenhuma")
