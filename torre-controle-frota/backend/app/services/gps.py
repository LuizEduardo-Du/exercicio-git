"""Processamento de GPS por viagem: saída, chegada, movimento, paradas, classificação e cascata (Fase 3)."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..domain.cascata import calcular_cascata
from ..domain.geo import Corredor, distancia_m
from ..domain.gps import Entrega, Local, Macro, Movimento, Posicao
from ..domain.modelos import EventoViagem, Fase, TransicaoInvalida, Viagem
from ..domain.paradas import aplicar_orcamento_descanso, classificar_automatica, detectar_paradas, movimento_antes, reconciliar


def _consecutivas(pos: list[Posicao], n: int, cond) -> int | None:
    """Índice da primeira posição de uma sequência de `n` posições seguidas que satisfazem `cond`."""
    run = 0
    for i, x in enumerate(pos):
        run = run + 1 if cond(x) else 0
        if run >= n:
            return i - n + 1
    return None


def processar_viagem(t, v: Viagem, posicoes: list[Posicao], macros: list[Macro], agora: datetime) -> None:
    p = t.params
    rota = t.rotas_id[v.rota_id]
    locais: dict[str, Local] = {loc.id: loc for loc in t.locais}
    pos = sorted(posicoes, key=lambda x: x.t)
    if pos:
        ult = pos[-1]
        if v.ultima_posicao_em is None or ult.t >= v.ultima_posicao_em:
            v.ultima_posicao_em, v.ultima_lat, v.ultima_lon = ult.t, ult.lat, ult.lon
    if v.ultima_posicao_em is None:
        v.movimento = Movimento.DESCONHECIDO.value
        v.calculo.cascata = {k: round(x, 4) for k, x in calcular_cascata(v, agora).segmentos.items()}
        return
    _entregas(v, rota, locais, t)

    # ---- saída da origem (deslocamento confirmado por N posições; ruído isolado não conta) ----
    origem = locais.get(rota.origem_local_id or "")
    if v.saida_origem_em is None:
        apos = [x for x in pos if x.t >= v.inicio_em]
        ref = (origem.lat, origem.lon) if origem else ((apos[0].lat, apos[0].lon) if apos else None)
        if ref is not None:
            lim = max(origem.raio_m if origem else 0, p.saida_km * 1000)
            k = _consecutivas(apos, p.saida_posicoes_confirmacao, lambda x: distancia_m(ref[0], ref[1], x.lat, x.lon) > lim)
            if k is not None:
                v.saida_origem_em = apos[k].t
                v.eventos.append(EventoViagem(apos[k].t, "SAIDA", "Saída da origem confirmada por GPS"))
                if v.fase == Fase.DOCUMENTADA:
                    v.mudar_fase(Fase.EM_TRANSITO, "deslocamento confirmado por GPS", "sistema", apos[k].t)

    # ---- entregas / chegada ao destino (geocerca) ----
    for e in sorted(v.entregas, key=lambda e: e.sequencia):
        loc = locais.get(e.local_id or "")
        if loc is None or e.status in ("CONCLUIDA", "CANCELADA"):
            continue
        ultima = e.sequencia == max(x.sequencia for x in v.entregas)
        base = [x for x in pos if x.t >= (v.saida_origem_em or v.inicio_em)]
        raio = loc.raio_m or p.raio_local_padrao_m
        dentro = lambda x, loc=loc, raio=raio: distancia_m(loc.lat, loc.lon, x.lat, x.lon) <= raio  # noqa: E731
        if e.chegada_em is None:
            k = _consecutivas(base, p.chegada_posicoes_confirmacao, dentro)
            if k is None:
                break  # as próximas entregas só vêm depois desta
            e.chegada_em, e.status = base[k].t, "NO_LOCAL"
            v.eventos.append(EventoViagem(e.chegada_em, "CHEGADA", f"Chegou ao local da entrega {e.sequencia}: {e.nome}"))
            if ultima:
                v.chegada_destino_em = e.chegada_em
                if v.fase in (Fase.DOCUMENTADA, Fase.EM_TRANSITO):
                    v.mudar_fase(Fase.NO_DESTINO, "entrada na geocerca do último destino", "sistema", e.chegada_em)
        if not ultima and e.chegada_em is not None:  # entrega intermediária termina quando o veículo sai
            apos = [x for x in base if x.t > e.chegada_em]
            k = _consecutivas(apos, p.saida_parada_posicoes, lambda x, d=dentro: not d(x))
            if k is not None:
                e.fim_descarga_em, e.status = apos[k].t, "CONCLUIDA"
                v.eventos.append(EventoViagem(e.fim_descarga_em, "ENTREGA", f"Entrega {e.sequencia} concluída: {e.nome}"))
            else:
                break

    # ---- paradas: detecta, reconcilia, classifica, aplica orçamento de descanso ----
    desde = v.gps_ancora_em or (v.inicio_em - timedelta(hours=p.janela_pre_cte_h))
    detectadas = detectar_paradas(pos, macros, p, agora)
    antes = {x.id: x.fim_em is None for x in v.paradas}
    v.paradas, removidos = reconciliar(v.paradas, detectadas, desde)
    t.repo.paradas_removidas.extend(removidos)
    ordenadas = sorted(v.paradas, key=lambda x: x.inicio_em)
    from dataclasses import replace

    from ..domain.jornada import calcular_jornada
    for i, par in enumerate(ordenadas):
        antes_v = replace(v, paradas=ordenadas[:i])  # estado da jornada no instante em que esta parada começou
        trab = calcular_jornada(antes_v, par.inicio_em, p).trabalho_min
        classificar_automatica(par, list(t.locais), p, agora, movimento_antes(par, ordenadas[:i], v.saida_origem_em), trab)
    aplicar_orcamento_descanso(ordenadas, p)
    for par in ordenadas:
        if par.id not in antes:
            v.eventos.append(EventoViagem(par.inicio_em, "PARADA_INICIO", f"Parada iniciada ({par.motivo or 'sem classificação'})"))
            if par.fim_em is not None:  # já nasceu fechada (ex.: processada num ciclo posterior)
                v.eventos.append(EventoViagem(par.fim_em, "PARADA_FIM", f"Parada encerrada após {par.duracao_min(agora):.0f} min"))
        elif antes[par.id] and par.fim_em is not None:
            v.eventos.append(EventoViagem(par.fim_em, "PARADA_FIM", f"Parada encerrada após {par.duracao_min(agora):.0f} min"))
    fechadas = [x.inicio_em for x in ordenadas if x.fim_em]
    if v.saida_origem_em and fechadas:
        # âncora = INÍCIO da última parada fechada: ela é relida a cada ciclo, então uma parada que foi cortada por uma
        # lacuna de sinal volta a se unir quando as posições do buffer chegam. Paradas mais antigas só reprocessam
        # se chegar posição antiga (ver Persistencia.janela_viagem).
        v.gps_ancora_em = max(fechadas)

    # ---- movimento e dados defasados ----
    defasado = agora - v.ultima_posicao_em > timedelta(minutes=p.sem_sinal_min)
    novo = (Movimento.SEM_SINAL if defasado else
            Movimento.PARADO if any(x.fim_em is None for x in ordenadas) else Movimento.EM_MOVIMENTO).value
    if novo != v.movimento:
        v.eventos.append(EventoViagem(agora, "MOVIMENTO", f"{v.movimento} → {novo}"))
        v.movimento = novo
    v.calculo.dados_defasados = defasado

    # ---- progresso no corredor, desvio de rota e velocidade média própria ----
    if rota.corredor and v.ultima_lat is not None:
        c = Corredor(rota.corredor)
        km, _ = c.progresso_km(v.ultima_lat, v.ultima_lon)
        v.km_percorridos, v.km_restantes = round(km, 1), round(max(0.0, c.comprimento_km - km), 1)
        n = 0
        for x in reversed(pos[-60:]):
            if c.progresso_km(x.lat, x.lon)[1] > p.corredor_buffer_km:
                n += 1
            else:
                break
        v.desvio_consecutivo = n
    recentes = [x.vel for x in pos if x.t >= agora - timedelta(hours=p.janela_velocidade_h) and x.vel >= 10]
    v.vel_media_kmh = round(sum(recentes) / len(recentes), 1) if len(recentes) >= p.amostra_velocidade_min else None
    # ---- botão de pânico (macro do rastreador) ----
    corte = v.emergencia_macro_em or (v.inicio_em - timedelta(hours=p.janela_pre_cte_h))
    pan = [m.t for m in macros if m.codigo == "PANICO" and m.t > corte]
    if pan:
        v.emergencia_macro_em = max(pan)
        t.panico_pendente.append(v.id)
    casc = calcular_cascata(v, agora)
    v.calculo.cascata = {k: round(x, 4) for k, x in casc.segmentos.items()}


def _entregas(v: Viagem, rota, locais: dict[str, Local], t) -> None:
    """Fallback: viagem sem entregas ganha a entrega do destino da rota (se os locais estiverem cadastrados)."""
    if v.entregas or rota.destino_local_id is None:
        return
    d = locais.get(rota.destino_local_id)
    if d is not None:
        v.entregas.append(Entrega(1, d.nome, d.id, v.cliente))


def reclassificar_manual(v: Viagem, parada_id: str, categoria: str, motivo: str, observacao: str | None,
                         autor: str, agora: datetime) -> None:
    from ..domain.gps import CATEGORIAS, MOTIVOS_POR_CATEGORIA
    par = next((x for x in v.paradas if x.id == parada_id), None)
    if par is None:
        raise KeyError(parada_id)
    if categoria not in CATEGORIAS:
        raise TransicaoInvalida(f"categoria inválida: {categoria}")
    if categoria != "PENDENTE" and motivo not in MOTIVOS_POR_CATEGORIA[categoria]:
        raise TransicaoInvalida(f"motivo {motivo} não é válido para {categoria}")
    par.categoria, par.motivo = categoria, (motivo or None)
    par.classificado_por, par.classificado_autor, par.classificado_em = "PLANTONISTA", autor, agora
    par.observacao, par.causa_parada_id = observacao, None
    v.version += 1
    v.eventos.append(EventoViagem(agora, "PARADA_CLASSIFICADA", f"{motivo or 'PENDENTE'} / {categoria}", autor))
