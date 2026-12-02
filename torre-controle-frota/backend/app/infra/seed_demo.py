"""Dados FICTÍCIOS de demonstração: rota Candeias → LEM e usuários. Idempotente."""
from __future__ import annotations

import psycopg
from argon2 import PasswordHasher

from .demo_geo import CORREDOR, LOCAIS

HIST = [62, 68, 72, 74, 78, 84, 88, 92, 96]
USUARIOS = [  # login, nome, perfil, tipo, senha, redes
    ("visualizador", "Visualizador Demo", "VISUALIZADOR", "PESSOA", "visu123", None),
    ("plantonista", "Plantonista Demo", "PLANTONISTA", "PESSOA", "plantao123", None),
    ("supervisor", "Supervisor Demo", "SUPERVISOR", "PESSOA", "super123", None),
    ("gestor", "Gestor Demo", "GESTOR", "PESSOA", "gestor123", None),
    ("admin", "Administrador Demo", "ADMIN", "PESSOA", "admin123", None),
    ("tv", "Tela da Sala (dispositivo)", "VISUALIZADOR", "DISPOSITIVO", "tv-sala-123", ["127.0.0.0/8", "::1/128"]),
]


def semear(dsn_admin: str) -> None:
    ph = PasswordHasher()
    with psycopg.connect(dsn_admin) as c:
        c.execute("""INSERT INTO rota (descricao, origem_municipio_ibge, destino_municipio_ibge, distancia_km, sla_horas,
                       tolerancia_horas, lead_time_historico_h)
                     SELECT 'Candeias/BA → Luís Eduardo Magalhães/BA', '2906501', '2919553', 920, 48, 4, %s::jsonb
                     WHERE NOT EXISTS (SELECT 1 FROM rota WHERE descricao LIKE 'Candeias/BA%%')""", (str(HIST),))
        for nome, tipo, la, lo, raio, aut in LOCAIS:
            c.execute("""INSERT INTO local (nome, tipo, autorizado_produto_perigoso, geom, raio_m)
                         SELECT %s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s
                         WHERE NOT EXISTS (SELECT 1 FROM local WHERE nome = %s)""", (nome, tipo, aut, lo, la, raio, nome))
        linha = "LINESTRING(" + ",".join(f"{lo} {la}" for la, lo in CORREDOR.pontos) + ")"
        c.execute("""UPDATE rota SET origem_local_id = (SELECT id FROM local WHERE nome='Base Candeias'),
                       destino_local_id = (SELECT id FROM local WHERE nome='Cliente LEM'),
                       corredor = ST_GeogFromText(%s), corredor_buffer_km = 5, distancia_km = %s
                     WHERE descricao LIKE 'Candeias/BA%%'""", (linha, round(CORREDOR.comprimento_km, 1)))
        for login, nome, perfil, tipo, senha, redes in USUARIOS:
            c.execute("""INSERT INTO usuario (nome, login, senha_hash, tipo, perfil, redes_permitidas)
                         VALUES (%s,%s,%s,%s,%s,%s::cidr[]) ON CONFLICT (login) DO NOTHING""",
                      (nome, login, ph.hash(senha), tipo, perfil, redes))


if __name__ == "__main__":
    from ..config import settings
    semear(settings().db_dsn_admin)
    print("seed ok")
