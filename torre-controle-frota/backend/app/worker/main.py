"""Worker: processo único (trava de líder por advisory lock), ciclo de cálculo, heartbeat e manutenção."""
from __future__ import annotations

import logging
import socket
import time
from datetime import datetime, timedelta, timezone

import psycopg

from ..adapters.sources.rastreador_ficticio import RastreadorFicticio
from ..adapters.sources.ttl_ficticio import TtlFicticio
from ..config import settings
from ..infra.db import LOCK_LIDER, criar_pool
from ..services.ingestao_gps import ingerir_posicoes
from ..services.uow import agora_utc, escrita

log = logging.getLogger("torre.worker")
INSTANCIA = f"{socket.gethostname()}:{__import__('os').getpid()}"


class Lider:
    """Conexão dedicada que segura `pg_try_advisory_lock`. Se a conexão cai, a trava cai junto."""

    def __init__(self, dsn: str):
        self.dsn, self.conn, self.lider = dsn, None, False

    def tentar(self) -> bool:
        try:
            if self.conn is None or self.conn.closed:
                self.conn = psycopg.connect(self.dsn, autocommit=True)
                self.lider = False
            if not self.lider:
                self.lider = bool(self.conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_LIDER,)).fetchone()[0])
            else:
                self.conn.execute("SELECT 1")  # detecta conexão morta
            return self.lider
        except psycopg.Error:
            self.conn, self.lider = None, False
            return False

    def soltar(self) -> None:
        if self.conn and not self.conn.closed:
            self.conn.close()
        self.conn, self.lider = None, False


def fonte_demo(pool):
    """TTL fictício com base de tempo persistida (reiniciar o worker não muda os dados de demonstração)."""
    with pool.connection() as c:
        c.execute("INSERT INTO estado_demo (chave, valor) VALUES ('base', %s) ON CONFLICT DO NOTHING",
                  (agora_utc().isoformat(),))
        base = c.execute("SELECT valor FROM estado_demo WHERE chave='base'").fetchone()[0]
    b = datetime.fromisoformat(base)
    return TtlFicticio(b), RastreadorFicticio(b)


def executar_ciclo(pool, fonte, rastreador=None, instancia: str = INSTANCIA, clock=agora_utc) -> None:
    """Um ciclo com heartbeat de início (commitado) e de fim: posições → TTL → paradas/prazo/alertas."""
    ini = clock()
    with pool.connection() as c:
        hb = c.execute("INSERT INTO worker_heartbeat (instancia, ciclo, iniciado_em, status) VALUES (%s,'CALCULO',%s,'EXECUTANDO') "
                       "RETURNING id", (instancia, ini)).fetchone()[0]
    try:
        if rastreador is not None:
            ingerir_posicoes(pool, rastreador, clock())
        with escrita(pool, fonte, clock) as (torre, _):
            torre.ciclo()
        status, erro = "OK", None
    except Exception as e:  # ciclo ruim não derruba o worker
        log.exception("ciclo falhou")
        status, erro = "ERRO", str(e)
    fim = clock()
    with pool.connection() as c:
        c.execute("UPDATE worker_heartbeat SET finalizado_em=%s, duracao_ms=%s, status=%s, erro=%s WHERE id=%s",
                  (fim, int((fim - ini).total_seconds() * 1000), status, erro, hb))


def manutencao(pool, cfg, instancia: str = INSTANCIA) -> dict:
    """Partições, descarte de histórico técnico e verificação da cadeia de auditoria."""
    with pool.connection() as c:
        particoes = c.execute("SELECT manter_particoes_posicao(%s)", (cfg.retencao_posicoes_dias,)).fetchone()[0]
        c.execute("DELETE FROM worker_heartbeat WHERE iniciado_em < now() - interval '7 days'")
        c.execute("DELETE FROM outbox_evento WHERE criado_em < now() - interval '7 days'")
        c.execute("DELETE FROM sessao WHERE expira_em < now()")
        ok, total, quebrado = c.execute("SELECT * FROM auditoria_verifica()").fetchone()
        c.execute("INSERT INTO worker_heartbeat (instancia, ciclo, iniciado_em, finalizado_em, duracao_ms, status, erro) "
                  "VALUES (%s,'AUDITORIA',now(),now(),0,%s,%s)",
                  (instancia, "OK" if ok else "ERRO", None if ok else f"cadeia quebrada no id {quebrado}"))
    if not ok:
        log.error("CADEIA DE AUDITORIA QUEBRADA no id %s", quebrado)
    return {"particoes_descartadas": particoes, "auditoria_ok": ok, "registros": total}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","n":"%(name)s","m":"%(message)s"}')
    cfg = settings()
    if cfg.fontes != "demo":
        raise SystemExit("TORRE_FONTES=%r não é suportado: só existem as fontes FICTÍCIAS (demo). Os adapters reais do TTL e do "
                         "rastreador dependem da Fase 0 (veja docs/PENDENCIAS.md)." % cfg.fontes)
    pool = criar_pool(cfg.db_dsn)
    fonte, rastreador = fonte_demo(pool)
    lider, ultima_manut = Lider(cfg.db_dsn), datetime.min.replace(tzinfo=timezone.utc)
    log.info("worker %s iniciado", INSTANCIA)
    while True:
        if not lider.tentar():
            time.sleep(min(cfg.ciclo_s, 5))
            continue
        executar_ciclo(pool, fonte, rastreador)
        if agora_utc() - ultima_manut > timedelta(hours=1):
            log.info("manutenção: %s", manutencao(pool, cfg))
            ultima_manut = agora_utc()
        time.sleep(cfg.ciclo_s)


if __name__ == "__main__":
    main()
