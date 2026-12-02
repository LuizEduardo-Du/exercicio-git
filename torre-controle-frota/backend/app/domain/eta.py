"""ETA por simulação do relógio de jornada (§10.4): determinístico e sem efeitos colaterais."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .jornada import Jornada
from .modelos import Parametros


@dataclass(frozen=True)
class ResultadoETA:
    chegada: datetime
    descansos: int       # descansos de 11 h exigidos antes de chegar
    pausas: int
    refeicoes: int


def simular_eta(agora: datetime, km_restantes: float, jornada: Jornada, vel_kmh: float, p: Parametros,
                passo_min: int | None = None) -> ResultadoETA:
    """Avança no tempo inserindo pausa, refeição e descanso de 11 h no primeiro momento em que a regra exigir."""
    if vel_kmh <= 0:
        raise ValueError("velocidade deve ser positiva")
    passo = float(passo_min or p.passo_sim_min)
    t, km, j = agora, float(km_restantes), jornada.copia()
    desc = paus = refe = 0
    if j.descanso_em_curso_min > 0:  # um descanso já em andamento termina antes de seguir
        t += timedelta(minutes=max(0.0, p.descanso_interjornada_min - j.descanso_em_curso_min))
        j.nova_jornada(t)  # conclui o descanso em curso (consome o orçamento, mas não é um descanso NOVO)
    for _ in range(100_000):  # trava de segurança
        if km <= 1e-9:
            break
        if j.trabalho_min >= j.jornada_max(p):
            t += timedelta(minutes=p.descanso_interjornada_min)
            j.nova_jornada(t)
            desc += 1
        elif j.precisa_refeicao(p):
            t += timedelta(minutes=p.refeicao_min)
            j.registrar_refeicao()
            refe += 1
        elif j.direcao_continua_min >= p.direcao_continua_max_min:
            t += timedelta(minutes=p.pausa_direcao_min)
            j.registrar_pausa()
            paus += 1
        else:
            dt = min(passo, j.minutos_ate_proximo_limite(p), km / vel_kmh * 60)
            km -= vel_kmh * dt / 60
            t += timedelta(minutes=dt)
            j.acumular_direcao(dt)
    return ResultadoETA(t, desc, paus, refe)


def degrau_previsto(sim: ResultadoETA, jornada: Jornada, p: Parametros) -> bool:
    """Há mais descansos de 11 h pela frente do que o orçamento da rota ainda comporta."""
    usados = jornada.descansos_realizados + (1 if jornada.descanso_em_curso_min > 0 else 0)
    restante = max(0, p.descansos_orcados - usados)
    return sim.descansos > restante


def velocidades(vel_media_viagem: float | None, p50_rota: float | None, p20_rota: float | None,
                p: Parametros) -> tuple[float, float]:
    """(P50, P80→usa a velocidade P20). Prioriza a média móvel da própria viagem quando há amostra."""
    v50 = vel_media_viagem or p50_rota or p.velocidade_padrao_kmh
    v20 = p20_rota or 0.8 * v50
    return v50, min(v20, v50)
