"""Prazo, ETA em modo SO_TEMPO e situação do prazo com histerese (§9.3, §10.4)."""
from __future__ import annotations

from datetime import datetime, timedelta

from .modelos import Calculo, Rota, Situacao, Viagem


def quantil(valores: list[float], q: float) -> float:
    """Quantil por interpolação linear. Determinístico."""
    v = sorted(valores)
    if not v:
        raise ValueError("sem amostras")
    pos = (len(v) - 1) * q
    i = int(pos)
    frac = pos - i
    return v[i] if i + 1 >= len(v) else v[i] * (1 - frac) + v[i + 1] * frac


def eta_so_tempo(inicio: datetime, agora: datetime, rota: Rota) -> tuple[datetime, datetime]:
    """ETA sem GPS: quantil 50/80% do lead time histórico, condicionado a lead time > decorrido."""
    decorrido = (agora - inicio).total_seconds() / 3600
    amostras = [h for h in rota.historico_lead_time_h if h > decorrido]
    if not amostras:  # já passou de todo o histórico: assume mais 6 h / 12 h
        return agora + timedelta(hours=6), agora + timedelta(hours=12)
    return (inicio + timedelta(hours=quantil(amostras, 0.5)),
            inicio + timedelta(hours=quantil(amostras, 0.8)))


def recalcular(v: Viagem, rota: Rota, agora: datetime,
               eta: tuple[datetime, datetime, str] | None = None) -> Calculo:
    """Atualiza e devolve o cálculo da viagem. Não altera a fase. `eta` = (P50, P80, modo) vindo da simulação de jornada;
    sem ele, usa o ETA por tempo (histórico da rota)."""
    c = v.calculo
    ref = v.chegada_em if v.chegada_em else agora
    c.horas_decorridas = max(0.0, (ref - v.inicio_em).total_seconds() / 3600)
    c.pct_sla = 100 * c.horas_decorridas / v.snapshot.sla_horas
    c.calculado_em = agora
    if not v.ativa:
        return c
    prazo, s = v.prazo_contratual_em, v.snapshot
    if v.chegada_destino_em is not None:  # já chegou (geocerca): o prazo foi cumprido ou não, em definitivo
        c.eta_p50 = c.eta_p80 = v.chegada_destino_em
        c.modo_eta, c.ciclos_ok = "CHEGOU", 0
        c.situacao = Situacao.ATRASADA if v.chegada_destino_em > prazo else Situacao.NO_PRAZO
        return c
    if eta is not None:
        c.eta_p50, c.eta_p80, c.modo_eta = eta
    else:
        c.eta_p50, c.eta_p80 = eta_so_tempo(v.inicio_em, agora, rota)
        c.modo_eta = "SO_TEMPO"
    if agora > prazo:
        c.situacao = Situacao.ATRASADA  # não volta
        c.ciclos_ok = 0
        return c
    limite = prazo - timedelta(hours=s.margem_risco_h)
    if c.situacao == Situacao.NO_PRAZO:
        if c.eta_p80 > limite:
            c.situacao, c.ciclos_ok = Situacao.EM_RISCO, 0
    elif c.situacao == Situacao.EM_RISCO:
        if c.eta_p80 < limite - timedelta(hours=s.histerese_risco_h):
            c.ciclos_ok += 1
            if c.ciclos_ok >= s.ciclos_confirmacao:
                c.situacao, c.ciclos_ok = Situacao.NO_PRAZO, 0
        else:
            c.ciclos_ok = 0
    return c


def cor_painel(v: Viagem) -> str:
    """verde = NO_PRAZO; amarelo = EM_RISCO com ETA P50 dentro do prazo; vermelho = resto."""
    c = v.calculo
    if c.situacao == Situacao.ATRASADA or (c.eta_p50 and c.eta_p50 > v.prazo_contratual_em):
        return "vermelho"
    return "amarelo" if c.situacao == Situacao.EM_RISCO else "verde"
