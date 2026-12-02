"""Conjunto de viagens para o backtest. O conjunto incluído é SINTÉTICO (gerado por simulação): serve para validar a
máquina de backtest. Calibrar limites exige viagens HISTÓRICAS REAIS anonimizadas (entregável da Fase 0)."""
from __future__ import annotations

import gzip
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..infra.demo_geo import CORREDOR, km_do_local

CAMINHO_PADRAO = Path(__file__).resolve().parents[3] / "data" / "backtest" / "viagens.json.gz"
L = CORREDOR.comprimento_km


PONTOS = sorted(km_do_local(n) for n in ("Posto Itaberaba", "Ponto de Parada Ibotirama"))


def _ponto_a_frente(km: float, rng: random.Random) -> float | None:
    """Próximo ponto autorizado a até 60 km (70% dos motoristas o usam; os demais param onde estão)."""
    alvo = next((k for k in PONTOS if k >= km), None)
    return alvo if alvo is not None and alvo - km <= 60 and rng.random() < 0.7 else None


def _viagem(rng: random.Random, i: int, t0: datetime, passo_min: int) -> dict:
    """Motorista simulado por uma máquina de estados INDEPENDENTE do motor: espera no pátio, direção com velocidade variável,
    pausa a cada 5 h 30 de direção, refeição, descanso de 11 h quando a jornada (direção + espera) chega a 10 h, e eventos
    aleatórios (fiscalização, pane). A espera conta na jornada (ADI 5322), como na lei — mas o motor NÃO conhece os sorteios."""
    espera_h = rng.choices([rng.uniform(0.3, 3), rng.uniform(3, 10), rng.uniform(10, 22)], weights=[0.5, 0.35, 0.15])[0]
    vel = rng.uniform(46, 62)
    km_fisc = km_do_local("Posto Fiscal Seabra")
    fisc = round(rng.uniform(0.5, 2.5), 2) if rng.random() < 0.4 else None
    pane = (rng.uniform(100, 700), round(rng.uniform(2, 8), 2)) if rng.random() < 0.15 else None
    passo = timedelta(minutes=passo_min)
    t, km, trab, ref, cont = t0 - timedelta(hours=4), 0.0, 0.0, 0.0, 0.0
    parado_ate, tipo, fim_chegada = None, "", None
    alvo_km, procurou = None, False
    pts: list[list] = []
    macros: list[list] = []
    macro_pend = None
    while fim_chegada is None or t < fim_chegada + timedelta(hours=1):
        v_atual = 0.0
        if parado_ate is not None:
            if t >= parado_ate:
                dur = passo_min
                if tipo == "descanso":
                    trab = ref = cont = 0.0
                elif tipo == "refeicao":
                    ref = cont = 0.0
                elif tipo == "pausa":
                    cont = 0.0
                parado_ate = None
        if parado_ate is None and km < L - 0.01:
            precisa = ("descanso" if trab >= 600 else "refeicao" if ref >= 360 else "pausa" if cont >= 330 else "")
            if precisa and alvo_km is None and not procurou:
                alvo_km, procurou = _ponto_a_frente(km, rng), True   # decide uma vez por parada
            if precisa and alvo_km is not None and km < alvo_km - 0.2:
                precisa = ""                                          # segue até o ponto (pode passar do limite por minutos)
            if precisa:
                km = alvo_km if alvo_km is not None else km
                alvo_km, procurou = None, False
                dur = {"descanso": timedelta(hours=11, minutes=rng.randint(0, 40)), "refeicao": timedelta(minutes=60),
                       "pausa": timedelta(minutes=30)}[precisa]
                parado_ate, tipo = t + dur, precisa
            elif fisc is not None and km >= km_fisc:
                parado_ate, tipo, macro_pend = t + timedelta(hours=fisc), "espera", "FISCALIZACAO"
                trab += fisc * 60
                ref += fisc * 60
                fisc = None
            elif pane is not None and km >= pane[0]:
                parado_ate, tipo, macro_pend = t + timedelta(hours=pane[1]), "espera", "PANE"
                trab += pane[1] * 60
                ref += pane[1] * 60
                pane = None
        if parado_ate is None and km < L - 0.01:
            if t < t0 + timedelta(hours=espera_h):  # esperando no pátio (conta na jornada)
                trab += passo_min
                ref += passo_min
            else:
                v_atual = vel * rng.uniform(0.85, 1.1)
                km = min(L, km + v_atual * passo_min / 60)
                trab += passo_min
                ref += passo_min
                cont += passo_min
                if km >= L - 0.01:
                    fim_chegada = t
        lat, lon = CORREDOR.ponto_em_km(km)
        lat += rng.uniform(-2e-4, 2e-4)
        lon += rng.uniform(-2e-4, 2e-4)
        pts.append([t.isoformat(), round(lat, 5), round(lon, 5), round(v_atual, 1)])
        if macro_pend and parado_ate is not None:
            macros.append([t.isoformat(), macro_pend])
            macro_pend = None
        t += passo
    return {"id": f"BT{i:03d}", "placa": f"BT{i:03d}", "autorizado_em": t0.isoformat(),
            "chegada_real_em": fim_chegada.isoformat(), "posicoes": pts, "macros": macros}


def gerar(n: int = 48, semente: int = 42, passo_min: int = 5) -> dict:
    rng = random.Random(semente)
    inicio = datetime(2026, 3, 2, 6, 0, tzinfo=timezone.utc)
    viagens = [_viagem(rng, i, inicio + timedelta(hours=7.3 * i), passo_min) for i in range(n)]
    return {"sintetico": True, "semente": semente, "aviso": "Dados SINTÉTICOS — não representam a operação real.",
            "viagens": viagens}


def salvar(dados: dict, caminho: Path = CAMINHO_PADRAO) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(caminho, "wt", encoding="utf-8") as f:
        json.dump(dados, f, separators=(",", ":"))
    return caminho


def carregar(caminho: Path = CAMINHO_PADRAO) -> dict:
    with gzip.open(caminho, "rt", encoding="utf-8") as f:
        return json.load(f)
