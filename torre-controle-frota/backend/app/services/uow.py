"""Unidades de trabalho: carregar → decidir no domínio → gravar (+ outbox) numa transação."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

import psycopg

from ..adapters.repositories.postgres import Persistencia
from ..infra.db import LOCK_ESCRITA
from .torre import Torre


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


class FonteNula:
    nome = "nenhuma"

    def ler(self, agora):  # leituras da API nunca ingerem
        return []


@contextmanager
def escrita(pool, fonte, clock=agora_utc) -> Iterator[tuple[Torre, Persistencia]]:
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ESCRITA,))
        p = Persistencia(conn)
        t = p.montar(fonte, clock)
        yield t, p
        p.persistir(t)


@contextmanager
def leitura(pool, clock=agora_utc) -> Iterator[tuple[Torre, Persistencia]]:
    with pool.connection() as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ  # visão consistente entre as consultas
        conn.read_only = True
        try:
            p = Persistencia(conn)
            yield p.montar(FonteNula(), clock), p
        finally:
            conn.rollback()
            conn.isolation_level = None
            conn.read_only = None
