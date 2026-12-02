"""Backtest do motor (RF-25): reexecuta o MESMO motor (Torre) ciclo a ciclo sobre viagens históricas, com relógio simulado.
Determinístico: mesma entrada, mesma saída."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from ..adapters.repositories.memoria import RepoMemoria
from ..adapters.sources.base import CteRegistro
from ..domain.gps import Local, Macro, Posicao
from ..domain.modelos import Parametros, Rota
from ..infra.demo_geo import CORREDOR, LOCAIS
from ..services.torre import Torre

METAS = {  # PROPOSTAS — precisam ser definidas/aprovadas com o usuário (gate da Fase 4)
    "cobertura_atraso_provavel_min": 0.80, "precisao_atraso_provavel_min": 0.70, "antecedencia_mediana_h_min": 8.0,
    "alertas_por_viagem_max": 6.0, "mae_eta_50pct_h_max": 3.0}
RUIDO = {"INICIO_ACOMPANHAMENTO", "CHEGADA_DESTINO", "APROXIMANDO_LIMITE_DIRECAO"}  # INFO: não contam como ruído


class _Fonte:
    nome = "backtest"

    def __init__(self, cte: CteRegistro):
        self.cte = cte

    def ler(self, agora: datetime) -> list[CteRegistro]:
        return [self.cte] if self.cte.autorizado_em <= agora else []


class _Relogio:
    def __init__(self, t: datetime):
        self.t = t

    def __call__(self) -> datetime:
        return self.t


class _RepoBacktest(RepoMemoria):
    """Entrega ao motor as posições 'recebidas até agora' — inclusive para a viagem aberta no próprio ciclo."""

    def __init__(self, pos, macros, rel):
        super().__init__()
        self._pos, self._macros, self._rel = pos, macros, rel

    def carregar_janela(self, torre, v) -> None:
        self.posicoes[v.id] = [p for p in self._pos if p.t <= self._rel.t]
        self.macros[v.id] = [m for m in self._macros if m.t <= self._rel.t]


def _rota() -> tuple[Rota, list[Local]]:
    locais = [Local(n, n, t, la, lo, r, a) for n, t, la, lo, r, a in LOCAIS]
    return (Rota("R", "Candeias/BA", "Luís Eduardo Magalhães/BA", 48, 4, (62, 68, 72, 74, 78, 84, 88, 92, 96),
                 "Base Candeias", "Cliente LEM", CORREDOR.pontos, 58.0, 45.0), locais)


def simular_viagem(d: dict, passo_min: int, params: Parametros | None = None) -> dict:
    t0 = datetime.fromisoformat(d["autorizado_em"])
    chegada = datetime.fromisoformat(d["chegada_real_em"])
    rota, locais = _rota()
    cte = CteRegistro(f"BT-{d['id']}", "NORMAL", rota.origem, rota.destino, "Cliente", t0, t0, placa=d["placa"], motorista="BT")
    rel = _Relogio(t0)
    t = Torre(_Fonte(cte), [rota], rel, params or Parametros(), locais)
    pos = sorted((Posicao(datetime.fromisoformat(a), la, lo, vel) for a, la, lo, vel in d["posicoes"]), key=lambda x: x.t)
    macros = [Macro(datetime.fromisoformat(a), c) for a, c in d["macros"]]
    t.repo = _RepoBacktest(pos, macros, rel)
    serie: list[tuple[datetime, datetime | None]] = []
    fim = chegada + timedelta(hours=1)
    k = 0
    while rel.t <= fim:
        v = next(iter(t.repo.viagens.values()), None)
        if v is not None:
            t.repo.carregar_janela(t, v)
        t.ciclo()
        v = next(iter(t.repo.viagens.values()), None)
        if v is not None:
            serie.append((rel.t, v.calculo.eta_p50))
        k += 1
        rel.t = t0 + timedelta(minutes=passo_min * k)
    v = next(iter(t.repo.viagens.values()))
    prazo = v.prazo_contratual_em
    primeiros: dict[str, datetime] = {}
    for a in t.alertas.alertas.values():
        if a.regra not in primeiros or a.aberto_em < primeiros[a.regra]:
            primeiros[a.regra] = a.aberto_em
    por_regra: dict[str, int] = {}
    for a in t.alertas.alertas.values():
        if a.regra not in RUIDO and a.severidade.value != "INFO":
            por_regra[a.regra] = por_regra.get(a.regra, 0) + 1
    contagem = sum(por_regra.values())
    erros = {}
    for f in (0.25, 0.5, 0.75):
        alvo = t0 + (chegada - t0) * f
        eta = next((e for tt, e in reversed(serie) if tt <= alvo and e is not None), None)
        erros[str(f)] = None if eta is None else round((eta - chegada).total_seconds() / 3600, 2)
    ap = primeiros.get("ATRASO_PROVAVEL")
    return {"id": d["id"], "lead_time_h": round((chegada - t0).total_seconds() / 3600, 2), "atrasou": chegada > prazo,
            "aviso_atraso_provavel": ap is not None and ap < chegada,
            "antecedencia_h": None if ap is None else round((prazo - ap).total_seconds() / 3600, 2),
            "alertas": contagem, "por_regra": por_regra, "erro_eta_p50_h": erros,
            "p80_cobre": (None if serie[-1][1] is None else True)}


def rodar_backtest(dados: dict, passo_min: int = 30, params: Parametros | None = None) -> dict:
    res = [simular_viagem(d, passo_min, params) for d in dados["viagens"]]
    atrasadas = [r for r in res if r["atrasou"]]
    avisadas = [r for r in res if r["aviso_atraso_provavel"]]
    vp = [r for r in avisadas if r["atrasou"]]
    ant = [r["antecedencia_h"] for r in atrasadas if r["aviso_atraso_provavel"] and r["antecedencia_h"] is not None]
    err = {f: [abs(r["erro_eta_p50_h"][f]) for r in res if r["erro_eta_p50_h"][f] is not None] for f in ("0.25", "0.5", "0.75")}
    vies = {f: [r["erro_eta_p50_h"][f] for r in res if r["erro_eta_p50_h"][f] is not None] for f in ("0.25", "0.5", "0.75")}
    m = {
        "viagens": len(res), "atrasadas": len(atrasadas), "sintetico": bool(dados.get("sintetico")), "passo_min": passo_min,
        "atraso_provavel": {"avisadas": len(avisadas), "verdadeiros_positivos": len(vp),
                            "precisao": round(len(vp) / len(avisadas), 3) if avisadas else None,
                            "cobertura": round(len(vp) / len(atrasadas), 3) if atrasadas else None},
        "antecedencia_h": {"mediana": round(statistics.median(ant), 2) if ant else None, "minima": min(ant) if ant else None,
                           "p25": round(statistics.quantiles(ant, n=4)[0], 2) if len(ant) >= 2 else None},
        "alertas_por_viagem": round(sum(r["alertas"] for r in res) / len(res), 2) if res else None,
        "alertas_por_regra": {k: round(sum(r["por_regra"].get(k, 0) for r in res) / len(res), 2)
                              for k in sorted({k for r in res for k in r["por_regra"]})},
        "erro_eta_p50_h": {f: {"mae": round(statistics.mean(err[f]), 2) if err[f] else None,
                               "vies": round(statistics.mean(vies[f]), 2) if vies[f] else None} for f in err},
    }
    m["metas"] = {
        "cobertura": (m["atraso_provavel"]["cobertura"] or 0) >= METAS["cobertura_atraso_provavel_min"],
        "precisao": (m["atraso_provavel"]["precisao"] or 0) >= METAS["precisao_atraso_provavel_min"],
        "antecedencia": (m["antecedencia_h"]["mediana"] or 0) >= METAS["antecedencia_mediana_h_min"],
        "ruido": (m["alertas_por_viagem"] or 99) <= METAS["alertas_por_viagem_max"],
        "mae_50pct": (m["erro_eta_p50_h"]["0.5"]["mae"] or 99) <= METAS["mae_eta_50pct_h_max"]}
    m["por_viagem"] = res
    return m
