"""Cascata do lead time (RF-19): decompõe [início do CT-e, fim] em segmentos que somam exatamente o total."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .gps import Parada
from .modelos import Fase, Viagem

SEGMENTOS = ["PATIO_ORIGEM", "DIRECAO", "ORCADO", "EXTRAORDINARIO", "NAO_JUSTIFICADO", "PENDENTE",
             "FILA_DESTINO", "DESCARGA"]


@dataclass
class Cascata:
    total_h: float
    segmentos: dict[str, float]
    extraordinarias: dict[str, float] = field(default_factory=dict)  # por motivo
    cobertura_pct: float = 100.0   # % das horas de parada em trânsito já classificadas
    incompleta: bool = False       # viagem ainda ativa: o total é "até agora"

    def soma_h(self) -> float:
        return sum(self.segmentos.values())


def _clip(a: datetime, b: datetime, lo: datetime, hi: datetime) -> float:
    ini, fim = max(a, lo), min(b, hi)
    return max(0.0, (fim - ini).total_seconds() / 3600)


def _disjuntas(paradas: list[Parada], agora: datetime) -> list[tuple[datetime, datetime, Parada]]:
    """Paradas ordenadas e sem sobreposição (um erro de detecção nunca pode contar a mesma hora duas vezes)."""
    out, fim_ant = [], None
    for p in sorted(paradas, key=lambda x: x.inicio_em):
        ini, fim = p.inicio_em, p.fim_em or agora
        if fim_ant is not None and ini < fim_ant:
            ini = fim_ant
        if fim > ini:
            out.append((ini, fim, p))
            fim_ant = fim
    return out


def calcular_cascata(v: Viagem, agora: datetime) -> Cascata:
    fim = v.chegada_em if v.fase == Fase.ENTREGUE and v.chegada_em else agora
    ini = v.inicio_em
    fim = max(fim, ini)
    s = min(max(v.saida_origem_em or fim, ini), fim)
    a = min(max(v.chegada_destino_em or fim, s), fim)
    seg = {k: 0.0 for k in SEGMENTOS}
    extra: dict[str, float] = {}
    seg["PATIO_ORIGEM"] = (s - ini).total_seconds() / 3600
    paradas = _disjuntas(v.paradas, agora)
    em_transito = 0.0
    pend_transito = 0.0
    for pi, pf, par in paradas:
        h = _clip(pi, pf, s, a)  # trecho entre a saída e a chegada
        if h > 0:
            em_transito += h
            if par.categoria == "ORCADA":
                seg["ORCADO"] += h
            elif par.categoria == "EXTRAORDINARIA_JUSTIFICADA":
                seg["EXTRAORDINARIO"] += h
                extra[par.motivo or "OUTRO"] = extra.get(par.motivo or "OUTRO", 0.0) + h
            elif par.categoria == "NAO_JUSTIFICADA":
                seg["NAO_JUSTIFICADO"] += h
            else:
                seg["PENDENTE"] += h
                pend_transito += h
    seg["DIRECAO"] = max(0.0, (a - s).total_seconds() / 3600 - em_transito)
    destino = (fim - a).total_seconds() / 3600
    fila = sum(_clip(pi, pf, a, fim) for pi, pf, par in paradas if par.motivo == "FILA_CLIENTE")
    seg["FILA_DESTINO"] = min(fila, destino)
    seg["DESCARGA"] = destino - seg["FILA_DESTINO"]
    cobertura = 100.0 if em_transito == 0 else 100 * (1 - pend_transito / em_transito)
    return Cascata((fim - ini).total_seconds() / 3600, seg, extra, cobertura, incompleta=v.ativa)
