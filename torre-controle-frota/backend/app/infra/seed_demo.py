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


PLACAS = ["ABC1A23", "DEF2B34", "GHI3C45", "JKL4D56", "MNO5E67", "PQR6F78", "STU7G89", "VWX8H90", "YZA9I01", "BCD0J12",
          "EFG1K23", "HIJ4M56", "LMN5N67"]
# parâmetros legais: (chave, valor, unidade, fundamento)
LEGAIS = [("DIRECAO_CONTINUA_MAX_MIN", 330, "min", "CTB art. 67-C"),
          ("PAUSA_DIRECAO_MIN", 30, "min", "CTB art. 67-C §1º (confirmar fracionamento)"),
          ("DESCANSO_INTERJORNADA_H", 11, "h", "CLT 235-C e CTB 67-C após a ADI 5322 (11 h CONTÍNUAS)"),
          ("JORNADA_NORMAL_H", 8, "h", "CLT art. 235-C"),
          ("HORAS_EXTRAS_MAX_H", 2, "h", "CLT art. 235-C (até 4 h só se a convenção coletiva previr)"),
          ("REFEICAO_MIN_H", 1, "h", "CLT art. 235-C"),
          ("TEMPO_ESPERA_CONTA_JORNADA", True, "bool", "ADI 5322"),
          ("PERMITE_DESCANSO_VEICULO_EM_MOVIMENTO", False, "bool", "ADI 5322"),
          ("DESCANSO_SEMANAL_H", None, "h", "CLT art. 235-D após a ADI 5322 — A VALIDAR")]
CAMPOS_LEGAIS = {"descanso_interjornada_min", "jornada_normal_min", "horas_extras_max_min", "refeicao_min",
                 "direcao_continua_max_min", "pausa_direcao_min", "tempo_espera_conta_jornada", "versao_regras"}


def semear_parametros(c) -> None:
    from dataclasses import fields

    from psycopg.types.json import Jsonb

    from ..domain.alertas import REGRAS
    from ..domain.modelos import Parametros
    d = Parametros()
    linhas = [(k, v, u, f, True) for k, v, u, f in LEGAIS]
    linhas += [(f.name.upper(), getattr(d, f.name), None, "valor inicial (ajustável)", False)
               for f in fields(Parametros) if f.name not in CAMPOS_LEGAIS]
    for chave, valor, un, fund, legal in linhas:
        c.execute("""INSERT INTO parametro (chave, valor, unidade, fundamento, requer_validacao_juridica)
                     SELECT %s,%s,%s,%s,%s WHERE NOT EXISTS (SELECT 1 FROM parametro WHERE chave=%s AND vigente_ate IS NULL)""",
                  (chave, Jsonb(valor), un, fund, legal, chave))
    cadeia = [{"nivel": 1, "apos_min": 15, "para": "SUPERVISOR"}, {"nivel": 2, "apos_min": 30, "para": "GESTOR"}]
    for cod, (auto, _desc) in REGRAS.items():
        c.execute("""INSERT INTO regra_alerta (codigo, versao, severidade_inicial, limites, escalonamento, auto_resolve)
                     VALUES (%s,1,'ATENCAO','{}',%s,%s) ON CONFLICT DO NOTHING""", (cod, Jsonb(cadeia), auto))


def semear_cadastro(c) -> None:
    """Veículos e motoristas FICTÍCIOS com validades relativas a hoje (para exercitar a conformidade pré-viagem)."""
    from datetime import date, timedelta
    h = date.today()
    ok = h + timedelta(days=200)
    especiais = {"ABC1A23": (h - timedelta(days=10), ok, ok),          # CIV vencido
                 "DEF2B34": (ok, h + timedelta(days=12), ok),          # CIPP vence em 12 dias
                 "GHI3C45": (ok, None, ok)}                            # sem dado de CIPP: nunca "OK"
    for placa in PLACAS + ["RBQ1A11", "RBQ2B22"]:
        civ, cipp, crlv = especiais.get(placa, (ok, ok, ok))
        c.execute("""INSERT INTO veiculo (placa, papel, civ_validade, cipp_validade, crlv_validade) VALUES (%s,%s,%s,%s,%s)
                     ON CONFLICT (placa) DO UPDATE SET civ_validade=EXCLUDED.civ_validade, cipp_validade=EXCLUDED.cipp_validade,
                       crlv_validade=EXCLUDED.crlv_validade""",
                  (placa, "REBOQUE" if placa.startswith("RBQ") else "TRACAO", civ, cipp, crlv))
    for i in range(1, 14):
        nome = f"Motorista {i:02d}"
        mopp = h - timedelta(days=5) if i == 4 else h + timedelta(days=300)   # Motorista 04 com MOPP vencido
        if not c.execute("SELECT 1 FROM motorista WHERE nome=%s", (nome,)).fetchone():
            c.execute("INSERT INTO motorista (nome, mopp_validade) VALUES (%s,%s)", (nome, mopp))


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
        c.execute("UPDATE rota SET velocidade_p50_kmh = 58, velocidade_p20_kmh = 45 WHERE descricao LIKE 'Candeias/BA%%'")
        semear_parametros(c)
        semear_cadastro(c)
        for login, nome, perfil, tipo, senha, redes in USUARIOS:
            c.execute("""INSERT INTO usuario (nome, login, senha_hash, tipo, perfil, redes_permitidas)
                         VALUES (%s,%s,%s,%s,%s,%s::cidr[]) ON CONFLICT (login) DO NOTHING""",
                      (nome, login, ph.hash(senha), tipo, perfil, redes))


if __name__ == "__main__":
    from ..config import settings
    semear(settings().db_dsn_admin)
    print("seed ok")
