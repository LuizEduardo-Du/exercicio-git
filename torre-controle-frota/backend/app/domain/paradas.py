"""Detecção (stay-point com histerese), classificação automática e orçamento de descanso (§10.2, §10.6)."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from .geo import distancia_m
from .gps import MOTIVOS_ESPERA, Local, Macro, Parada, ParadaDetectada, Posicao
from .modelos import Parametros

MACRO_MOTIVO = {  # código da macro do rastreador -> (motivo, categoria)
    "REFEICAO": ("REFEICAO", "ORCADA"),
    "ABASTECIMENTO": ("ABASTECIMENTO", "ORCADA"),
    "DESCANSO": ("DESCANSO_INTERJORNADA", "ORCADA"),
    "FISCALIZACAO": ("FISCALIZACAO", "EXTRAORDINARIA_JUSTIFICADA"),
    "PANE": ("PANE", "EXTRAORDINARIA_JUSTIFICADA"),
}


def detectar_paradas(posicoes: list[Posicao], macros: list[Macro], p: Parametros,
                     agora: datetime) -> list[ParadaDetectada]:
    """Parada = posições dentro de `parada_raio_m` da âncora por ≥ `parada_min_minutos`, com velocidade ≈ 0.
    O cluster só fecha após `saida_parada_posicoes` posições seguidas fora do raio: ruído isolado não encerra nem inicia."""
    pos = sorted(posicoes, key=lambda x: x.t)
    saida: list[ParadaDetectada] = []

    def fechar(cluster: list[Posicao], aberta: bool) -> None:
        if len(cluster) < 2:
            return
        dur = (cluster[-1].t - cluster[0].t).total_seconds() / 60
        if dur < p.parada_min_minutos or statistics.median(c.vel for c in cluster) > p.vel_parada_kmh:
            return
        ini, fim = cluster[0].t, cluster[-1].t
        m = next((m.codigo for m in sorted(macros, key=lambda m: m.t)
                  if ini - timedelta(minutes=10) <= m.t <= fim + timedelta(minutes=10)), None)
        lat = statistics.median(c.lat for c in cluster)
        lon = statistics.median(c.lon for c in cluster)
        saida.append(ParadaDetectada(ini, None if aberta else fim, lat, lon, m))

    i, n = 0, len(pos)
    while i < n:
        ancora, cluster = pos[i], [pos[i]]
        fora: list[int] = []
        i += 1
        while i < n:
            if distancia_m(ancora.lat, ancora.lon, pos[i].lat, pos[i].lon) <= p.parada_raio_m:
                cluster.append(pos[i])
                fora = []
            else:
                fora.append(i)
                if len(fora) >= p.saida_parada_posicoes:
                    break
            i += 1
        if i < n:  # saiu: fecha e reancora na primeira posição fora (repete as demais)
            fechar(cluster, aberta=False)
            i = fora[0]
        else:
            recente = (agora - cluster[-1].t) <= timedelta(minutes=p.sem_sinal_min)
            fechar(cluster, aberta=recente)
    return saida


def reconciliar(existentes: list[Parada], detectadas: list[ParadaDetectada], desde: datetime) -> tuple[list[Parada], list[str]]:
    """Casa as detecções da janela com as paradas existentes (por sobreposição), preservando id e classificação manual."""
    janela = [e for e in existentes if e.inicio_em >= desde or e.fim_em is None]
    fora = [e for e in existentes if e not in janela]
    usadas: set[str] = set()
    novas: list[Parada] = []
    for d in detectadas:
        fim_d = d.fim_em or datetime.max.replace(tzinfo=d.inicio_em.tzinfo)
        alvo = next((e for e in janela if e.id not in usadas
                     and e.inicio_em <= fim_d and (e.fim_em or datetime.max.replace(tzinfo=e.inicio_em.tzinfo)) >= d.inicio_em), None)
        if alvo is None:
            novas.append(Parada(d.id, d.inicio_em, d.fim_em, d.lat, d.lon, observacao=f"macro:{d.macro}" if d.macro else None))
        else:
            usadas.add(alvo.id)
            alvo.inicio_em, alvo.fim_em, alvo.lat, alvo.lon = d.inicio_em, d.fim_em, d.lat, d.lon
            if d.macro and not alvo.manual:
                alvo.observacao = f"macro:{d.macro}"
            novas.append(alvo)
    removidos = [e.id for e in janela if e.id not in usadas and not e.manual]
    manter = [e for e in janela if e.id not in usadas and e.manual]
    return sorted(fora + novas + manter, key=lambda x: x.inicio_em), removidos


def _local_mais_proximo(lat: float, lon: float, locais: list[Local], p: Parametros) -> Local | None:
    melhor: tuple[float, Local] | None = None
    for loc in locais:
        d = distancia_m(lat, lon, loc.lat, loc.lon)
        if d <= (loc.raio_m or p.raio_local_padrao_m) and (melhor is None or d < melhor[0]):
            melhor = (d, loc)
    return melhor[1] if melhor else None


def classificar_automatica(par: Parada, locais: list[Local], p: Parametros, agora: datetime,
                           movimento_antes_min: float, trabalho_antes_min: float = 0.0) -> None:
    """Primeira regra que se aplicar vence: macro → local cadastrado → jornada → PENDENTE. Não mexe em manual."""
    if par.manual:
        return
    dur = par.duracao_min(agora)
    par.causa_parada_id = None
    macro = par.observacao[6:] if par.observacao and par.observacao.startswith("macro:") else None
    loc = _local_mais_proximo(par.lat, par.lon, locais, p)
    par.local_id = loc.id if loc else None

    def set_(cat: str, mot: str | None, por: str) -> None:
        par.categoria, par.motivo, par.classificado_por, par.classificado_em = cat, mot, por, agora

    if macro and macro in MACRO_MOTIVO:
        mot, cat = MACRO_MOTIVO[macro]
        return set_(cat, mot, "MACRO")
    if loc is not None:
        if loc.tipo == "BASE":
            return set_("PENDENTE", "ESPERA_ORIGEM", "SISTEMA")  # medido na cascata; não imputado ao motorista
        if loc.tipo == "CLIENTE":
            return set_("ORCADA", "DESCARGA", "SISTEMA")
        if loc.tipo == "POSTO_FISCAL":
            return set_("EXTRAORDINARIA_JUSTIFICADA", "FISCALIZACAO", "SISTEMA")
        if loc.tipo == "POSTO" and dur < p.descanso_interjornada_min:
            return set_("ORCADA", "ABASTECIMENTO" if dur < p.abastecimento_max_min else "REFEICAO", "SISTEMA")
        if loc.tipo == "PONTO_PARADA" and dur >= p.pausa_max_min:
            return set_("ORCADA", "DESCANSO_INTERJORNADA", "SISTEMA")
        if loc.tipo == "PONTO_PARADA":
            return set_("ORCADA", "PAUSA_DIRECAO" if dur < p.abastecimento_max_min else "REFEICAO", "SISTEMA")
    jornada_cheia = trabalho_antes_min >= p.jornada_normal_min + p.horas_extras_max_min - 15
    if dur >= p.descanso_interjornada_min or (dur >= p.pausa_max_min and jornada_cheia):
        # parada longa depois de uma jornada cheia é o descanso de 11 h em andamento (provisório até fechar)
        return set_("ORCADA", "DESCANSO_INTERJORNADA", "SISTEMA")
    if p.pausa_direcao_min <= dur <= p.pausa_max_min and movimento_antes_min >= p.pausa_janela_min:
        return set_("ORCADA", "PAUSA_DIRECAO", "SISTEMA")
    par.categoria, par.motivo, par.classificado_por = "PENDENTE", None, None


def aplicar_orcamento_descanso(paradas: list[Parada], p: Parametros) -> None:
    """Descanso dentro do orçamento da rota = ORCADA. Descanso excedente herda a categoria da sua causa (espera
    justificada anterior); sem causa conhecida fica PENDENTE para decisão humana (§10.2)."""
    n = 0
    anteriores: list[Parada] = []
    for par in sorted(paradas, key=lambda x: x.inicio_em):
        if par.motivo == "DESCANSO_INTERJORNADA":
            n += 1
            if not par.manual:
                if n <= p.descansos_orcados:
                    par.categoria, par.causa_parada_id = "ORCADA", None
                else:
                    causa = next((a for a in reversed(anteriores) if a.categoria == "EXTRAORDINARIA_JUSTIFICADA"
                                  and a.motivo in MOTIVOS_ESPERA), None)
                    if causa is not None:
                        par.categoria, par.causa_parada_id = "EXTRAORDINARIA_JUSTIFICADA", causa.id
                    else:
                        par.categoria, par.causa_parada_id = "PENDENTE", None
        anteriores.append(par)


def movimento_antes(par: Parada, anteriores: list[Parada], inicio_mov: datetime | None) -> float:
    """Minutos em movimento entre o fim da parada anterior (ou a saída da origem) e o início desta."""
    ref = max([a.fim_em for a in anteriores if a.fim_em and a.fim_em <= par.inicio_em] + ([inicio_mov] if inicio_mov else []),
              default=None)
    return 0.0 if ref is None else max(0.0, (par.inicio_em - ref).total_seconds() / 60)
