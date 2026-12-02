from __future__ import annotations

from psycopg_pool import ConnectionPool

LOCK_LIDER = 7741000        # sessão: quem é o worker ativo
LOCK_ESCRITA = 7741002      # transação: serializa escritas (worker + ações humanas)


def criar_pool(dsn: str, min_size: int = 1, max_size: int = 8) -> ConnectionPool:
    p = ConnectionPool(dsn, min_size=min_size, max_size=max_size, open=False, kwargs={"autocommit": False})
    p.open(wait=True, timeout=10)
    return p
