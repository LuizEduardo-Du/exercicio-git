"""Relógio de jornada do motorista (§10.3) — INDICADOR OPERACIONAL, não prova legal (a prova é o tacógrafo/CONTRAN 525)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta

from .modelos import Fase, Parametros, Viagem


@dataclass
class Jornada:
    direcao_continua_min: float = 0.0
    trabalho_min: float = 0.0              # direção + espera na jornada atual
    desde_refeicao_min: float = 0.0
    descansos_realizados: int = 0
    inicio_jornada_em: datetime | None = None
    ultimo_descanso_fim_em: datetime | None = None
    jornada_inicial_incerta: bool = False
    descanso_em_curso_min: float = 0.0     # minutos de um descanso de 11 h ainda em andamento

    def copia(self) -> Jornada:
        return replace(self)

    def jornada_max(self, p: Parametros) -> float:
        return p.jornada_normal_min + p.horas_extras_max_min

    def nova_jornada(self, t: datetime | None = None) -> None:
        self.direcao_continua_min = self.trabalho_min = self.desde_refeicao_min = self.descanso_em_curso_min = 0.0
        self.descansos_realizados += 1
        self.ultimo_descanso_fim_em = self.inicio_jornada_em = t

    def acumular_direcao(self, m: float) -> None:
        self.direcao_continua_min += m
        self.trabalho_min += m
        self.desde_refeicao_min += m

    def acumular_espera(self, m: float, p: Parametros) -> None:
        if p.tempo_espera_conta_jornada:  # ADI 5322: o tempo de espera conta na jornada
            self.trabalho_min += m
            self.desde_refeicao_min += m
        if m >= p.pausa_direcao_min:
            self.direcao_continua_min = 0.0

    def registrar_pausa(self) -> None:
        self.direcao_continua_min = 0.0

    def registrar_refeicao(self) -> None:
        self.direcao_continua_min = self.desde_refeicao_min = 0.0

    def precisa_refeicao(self, p: Parametros) -> bool:
        return self.desde_refeicao_min >= p.refeicao_apos_trabalho_min

    def minutos_ate_proximo_limite(self, p: Parametros) -> float:
        return max(0.0, min(self.jornada_max(p) - self.trabalho_min, p.direcao_continua_max_min - self.direcao_continua_min,
                            p.refeicao_apos_trabalho_min - self.desde_refeicao_min))

    def como_dict(self) -> dict[str, object]:
        d = asdict(self)
        return {k: (x.isoformat() if isinstance(x, datetime) else (round(x, 1) if isinstance(x, float) else x)) for k, x in d.items()}


MOTIVOS_PAUSA = {"PAUSA_DIRECAO", "REFEICAO"}


def calcular_jornada(v: Viagem, agora: datetime, p: Parametros) -> Jornada:
    """Reproduz a viagem (paradas classificadas + trechos em movimento) e devolve o estado atual da jornada."""
    j = Jornada()
    ps = sorted((x for x in v.paradas if x.fim_em is None or x.fim_em > v.inicio_em - timedelta(hours=p.janela_pre_cte_h)),
                key=lambda x: x.inicio_em)
    origem = next((x for x in ps if x.motivo == "ESPERA_ORIGEM"), None)
    if origem is not None:
        cursor = origem.inicio_em  # chegada à base conhecida pelo GPS
    else:
        j.jornada_inicial_incerta = True  # não sabemos quando a jornada começou: hipótese conservadora
        j.trabalho_min = j.desde_refeicao_min = float(p.jornada_consumida_inicio_min)
        cursor = v.inicio_em
    j.inicio_jornada_em = cursor
    saida = v.saida_origem_em

    def trecho(a: datetime, b: datetime) -> None:
        """[a, b] sem parada: espera no pátio até a saída, direção depois dela."""
        if b <= a:
            return
        corte = b if saida is None else min(max(saida, a), b)
        if corte > a:
            j.acumular_espera((corte - a).total_seconds() / 60, p)
        if b > corte:
            j.acumular_direcao((b - corte).total_seconds() / 60)

    for par in ps:
        ini = max(par.inicio_em, cursor)
        trecho(cursor, ini)
        fim = par.fim_em or agora
        d = max(0.0, (fim - ini).total_seconds() / 60)
        cursor = max(cursor, fim)
        if par.motivo == "DESCANSO_INTERJORNADA":
            if d >= p.descanso_interjornada_min:
                j.nova_jornada(fim)
            else:
                j.descanso_em_curso_min = d if par.fim_em is None else 0.0
                if par.fim_em is not None:
                    j.acumular_espera(d, p)
        elif par.motivo in MOTIVOS_PAUSA and d >= p.pausa_direcao_min:
            (j.registrar_refeicao if d >= p.refeicao_min else j.registrar_pausa)()  # parada de ≥ 1 h também cumpre a refeição
        else:
            j.acumular_espera(d, p)
    if v.fase in (Fase.DOCUMENTADA, Fase.EM_TRANSITO):
        trecho(cursor, agora)
    return j
