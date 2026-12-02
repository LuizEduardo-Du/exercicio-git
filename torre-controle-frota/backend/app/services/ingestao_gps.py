"""Ingestão de posições do rastreador: idempotente, por marca d'água de recebimento (pega posição antiga que chega tarde)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..adapters.sources.base import RastreadorAdapter

SOBREPOSICAO = timedelta(minutes=5)   # relê um pouco para trás; o upsert idempotente absorve a repetição
EPOCA = datetime(2000, 1, 1, tzinfo=timezone.utc)


def ingerir_posicoes(pool, rastreador: RastreadorAdapter, agora: datetime) -> dict:
    with pool.connection() as c:
        r = c.execute("SELECT marca_dagua->>'recebido_ate' FROM execucao_ingestao WHERE fonte=%s AND status='OK' "
                      "ORDER BY id DESC LIMIT 1", (rastreador.nome,)).fetchone()
        desde = (datetime.fromisoformat(r[0]) - SOBREPOSICAO) if r and r[0] else EPOCA
        try:
            brutas = rastreador.ler(desde, agora)
        except Exception as e:  # rastreador fora do ar: registra e segue (dados ficam defasados no painel)
            c.execute("INSERT INTO execucao_ingestao (fonte, iniciado_em, finalizado_em, status, erro) VALUES (%s,%s,%s,'ERRO',%s)",
                      (rastreador.nome, agora, agora, str(e)))
            return {"lidos": 0, "inseridos": 0, "erro": str(e)}
        ids: dict[str, str] = {}
        for placa in {b.placa for b in brutas}:
            ids[placa] = str(c.execute("INSERT INTO veiculo (placa, papel) VALUES (%s,'TRACAO') ON CONFLICT (placa) "
                                       "DO UPDATE SET placa = EXCLUDED.placa RETURNING id", (placa,)).fetchone()[0])
        for mes in {(b.registrado_em.year, b.registrado_em.month) for b in brutas}:  # garante a partição de cada mês
            c.execute("SELECT criar_particao_posicao(make_date(%s,%s,1))", mes)
        inseridos = 0
        with c.cursor() as cur:
            for b in brutas:
                cur.execute("""INSERT INTO posicao (veiculo_id, registrado_em, recebido_em, geom, velocidade_kmh, ignicao, odometro_km, fonte)
                      VALUES (%s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                            (ids[b.placa], b.registrado_em, b.recebido_em, b.lon, b.lat, b.vel, b.ignicao, b.odometro_km,
                             rastreador.nome))
                inseridos += cur.rowcount
                if b.macro:
                    cur.execute("INSERT INTO macro_rastreador (veiculo_id, registrado_em, codigo, fonte) VALUES (%s,%s,%s,%s) "
                                "ON CONFLICT DO NOTHING", (ids[b.placa], b.registrado_em, b.macro, rastreador.nome))
        from psycopg.types.json import Jsonb
        c.execute("""INSERT INTO execucao_ingestao (fonte, iniciado_em, finalizado_em, status, lidos, inseridos, marca_dagua)
              VALUES (%s,%s,%s,'OK',%s,%s,%s)""", (rastreador.nome, agora, agora, len(brutas), inseridos,
                                                    Jsonb({"recebido_ate": agora.isoformat()})))
        return {"lidos": len(brutas), "inseridos": inseridos, "erro": None}
