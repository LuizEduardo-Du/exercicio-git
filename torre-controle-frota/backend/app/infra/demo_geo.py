"""Geografia FICTÍCIA (aproximada) da rota Candeias → LEM, compartilhada pelo seed e pelo rastreador simulado.
Coordenadas aproximadas só para demonstração: NÃO usar como corredor oficial (a Fase 0/Admin define o real)."""
from __future__ import annotations

from ..domain.geo import Corredor

LOCAIS = [  # nome, tipo, lat, lon, raio_m, autorizado_pd
    ("Base Candeias", "BASE", -12.6717, -38.5469, 600, False),
    ("Posto Itaberaba", "POSTO", -12.5253, -40.3069, 400, True),
    ("Posto Fiscal Seabra", "POSTO_FISCAL", -12.4194, -41.7728, 400, False),
    ("Ponto de Parada Ibotirama", "PONTO_PARADA", -12.1826, -43.2085, 500, True),
    ("Cliente Barreiras", "CLIENTE", -12.1528, -44.9900, 700, False),
    ("Cliente LEM", "CLIENTE", -12.0963, -45.8061, 900, False),
]
INTERMEDIARIOS = [(-12.2664, -38.9663), (-12.45, -39.70), (-12.50, -41.00), (-12.30, -42.50), (-12.15, -44.10)]
_PONTOS = ([(LOCAIS[0][2], LOCAIS[0][3]), INTERMEDIARIOS[0], INTERMEDIARIOS[1], (LOCAIS[1][2], LOCAIS[1][3]),
            INTERMEDIARIOS[2], (LOCAIS[2][2], LOCAIS[2][3]), INTERMEDIARIOS[3], (LOCAIS[3][2], LOCAIS[3][3]),
            INTERMEDIARIOS[4], (LOCAIS[4][2], LOCAIS[4][3]), (LOCAIS[5][2], LOCAIS[5][3])])
CORREDOR = Corredor(tuple(_PONTOS))


def km_do_local(nome: str) -> float:
    for n, _t, la, lo, _r, _a in LOCAIS:
        if n == nome:
            return CORREDOR.progresso_km(la, lo)[0]
    raise KeyError(nome)
