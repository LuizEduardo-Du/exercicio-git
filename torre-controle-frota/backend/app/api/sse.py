"""SSE com replay por Last-Event-ID. O id do evento é o id da outbox; a fonte da verdade é o banco."""
from __future__ import annotations

import asyncio
import json
import logging

import psycopg
from fastapi.concurrency import run_in_threadpool

log = logging.getLogger("torre.sse")


class Notificador:
    """Escuta `LISTEN torre_eventos` e acorda os streams. Se cair, os streams ainda consultam a cada keepalive."""

    def __init__(self, dsn: str):
        self.dsn = dsn
        self.cond = asyncio.Condition()

    async def rodar(self) -> None:
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(self.dsn, autocommit=True) as c:
                    await c.execute("LISTEN torre_eventos")
                    async for _ in c.notifies():
                        async with self.cond:
                            self.cond.notify_all()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("LISTEN caiu: %s", e)
                await asyncio.sleep(2)

    async def esperar(self, timeout: float) -> None:
        async with self.cond:
            try:
                await asyncio.wait_for(self.cond.wait(), timeout)
            except asyncio.TimeoutError:
                pass


def buscar(pool, depois_de: int, limite: int = 500) -> list[tuple[int, str, dict]]:
    with pool.connection() as c:
        return [(i, t, p) for i, t, p in c.execute(
            "SELECT id, tipo, payload FROM outbox_evento WHERE id > %s ORDER BY id LIMIT %s", (depois_de, limite))]


def ultimo_id(pool) -> int:
    with pool.connection() as c:
        return c.execute("SELECT coalesce(max(id), 0) FROM outbox_evento").fetchone()[0]


def formatar(i: int, tipo: str, payload: dict) -> str:
    return f"id: {i}\nevent: {tipo}\ndata: {json.dumps(payload, default=str)}\n\n"


async def gerar_eventos(pool, notificador: Notificador, last_event_id: int | None, desconectado, keepalive_s: float = 15):
    """Gerador de bytes SSE. Sem Last-Event-ID começa do fim (só eventos novos)."""
    ultimo = last_event_id if last_event_id is not None else await run_in_threadpool(ultimo_id, pool)
    yield "retry: 3000\n\n"
    while not await desconectado():
        linhas = await run_in_threadpool(buscar, pool, ultimo)
        for i, tipo, payload in linhas:
            yield formatar(i, tipo, payload)
            ultimo = i
        if len(linhas) < 500:
            await notificador.esperar(keepalive_s)
            if not await desconectado() and not await run_in_threadpool(buscar, pool, ultimo, 1):
                yield ": keepalive\n\n"
