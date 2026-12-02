"""Motor de prazo (Fase 4): jornada, ETA por simulação, regras de alerta da §10.7, escalonamento e emergência."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..domain.conformidade import avaliar as avaliar_conformidade
from ..domain.eta import degrau_previsto, simular_eta, velocidades
from ..domain.geo import Corredor
from ..domain.jornada import Jornada, calcular_jornada
from ..domain.modelos import Fase, Severidade, Viagem

CADEIA_PADRAO = ["SUPERVISOR", "GESTOR"]  # nível 1, nível 2 (um passo de `escalonamento_min` entre eles)


def atualizar_eta(t, v: Viagem, agora: datetime) -> tuple[Jornada | None, tuple | None]:
    """Relógio de jornada + ETA P50/P80 por simulação. Sem GPS utilizável devolve (jornada|None, None) ⇒ ETA SO_TEMPO."""
    p, c = t.params, v.calculo
    if not v.ativa or v.ultima_posicao_em is None:
        return None, None
    j = calcular_jornada(v, agora, p)
    c.jornada = j.como_dict()
    if v.km_restantes is None or c.dados_defasados or v.fase not in (Fase.DOCUMENTADA, Fase.EM_TRANSITO):
        c.degrau_previsto = False
        return j, None
    rota = t.rotas_id[v.rota_id]
    v50, v20 = velocidades(v.vel_media_kmh, rota.velocidade_p50_kmh, rota.velocidade_p20_kmh, t.params)
    s50 = simular_eta(agora, v.km_restantes, j, v50, p)
    s80 = simular_eta(agora, v.km_restantes, j, v20, p)
    c.degrau_previsto = degrau_previsto(s50, j, p)
    c.jornada.update({"descansos_previstos": s50.descansos, "vel_p50_kmh": round(v50, 1), "vel_p20_kmh": round(v20, 1)})
    return j, (s50.chegada, s80.chegada, "SIMULACAO_GPS")


def proximo_ponto_autorizado(t, v: Viagem) -> str | None:
    rota = t.rotas_id[v.rota_id]
    if not rota.corredor or v.km_percorridos is None:
        return None
    cor = Corredor(rota.corredor)
    adiante = []
    for loc in t.locais:
        if loc.autorizado_pd and loc.tipo in ("POSTO", "PONTO_PARADA"):
            km, _ = cor.progresso_km(loc.lat, loc.lon)
            if km > v.km_percorridos + 1:
                adiante.append((km - v.km_percorridos, loc.nome))
    if not adiante:
        return None
    d, nome = min(adiante)
    return f"próximo ponto autorizado: {nome} a {d:.0f} km"


def avaliar_regras(t, v: Viagem, agora: datetime, j: Jornada | None) -> None:
    p, c, esc = t.params, v.calculo, f"viagem:{v.id}"
    al = t.alertas.avaliar
    tag = f"#{v.numero} {v.placa}"
    if j is not None:
        dc, movendo = j.direcao_continua_min, v.movimento == "EM_MOVIMENTO"
        sug = proximo_ponto_autorizado(t, v) or "sem ponto autorizado mapeado à frente"
        al("APROXIMANDO_LIMITE_DIRECAO", esc, movendo and p.aprox_limite_direcao_min <= dc <= p.direcao_continua_max_min,
           Severidade.INFO, f"{tag}: {dc:.0f} min de direção contínua; {sug}", agora, v.id)
        al("DIRECAO_CONTINUA_EXCEDIDA", esc, movendo and dc > p.direcao_continua_max_min, Severidade.CRITICO,
           f"{tag}: {dc:.0f} min de direção contínua (limite {p.direcao_continua_max_min})", agora, v.id)
    al("DEGRAU_JORNADA", esc, c.degrau_previsto, Severidade.ATENCAO,
       f"{tag}: o ETA exige um descanso de 11 h além do orçamento da rota", agora, v.id)
    al("ATRASO_PROVAVEL", esc, bool(c.eta_p50 and v.chegada_destino_em is None and c.eta_p50 > v.prazo_contratual_em),
       Severidade.CRITICO, f"{tag}: ETA P50 {c.eta_p50:%d/%m %H:%M} UTC passa do prazo" if c.eta_p50 else "", agora, v.id)
    nao_aut = False
    for par in v.paradas:
        recente = par.fim_em is None or (agora - par.fim_em) <= timedelta(hours=1)
        loc = next((x for x in t.locais if x.id == par.local_id), None)
        fora = loc is None or (not loc.autorizado_pd and loc.tipo not in ("BASE", "CLIENTE", "POSTO_FISCAL"))
        if recente and fora and par.duracao_min(agora) >= p.parada_nao_autorizada_min:
            nao_aut = True
    al("PARADA_LOCAL_NAO_AUTORIZADO", esc, nao_aut, Severidade.ATENCAO,
       f"{tag}: parada longa fora de local autorizado para produtos perigosos", agora, v.id)
    al("DESVIO_ROTA", esc, v.desvio_consecutivo >= p.desvio_posicoes, Severidade.ATENCAO,
       f"{tag}: fora do corredor da rota há {v.desvio_consecutivo} posições", agora, v.id)


def avaliar_conformidade_viagem(t, v: Viagem, agora: datetime) -> None:
    if v.id not in t.repo.conformidade_dados:  # viagem aberta neste ciclo
        t.repo.carregar_conformidade(v)
    dados = t.repo.conformidade_dados.get(v.id, [])
    v.conformidade = avaliar_conformidade(dados, agora.date(), t.params.conformidade_aviso_dias)
    esc, tag = f"viagem:{v.id}", f"#{v.numero} {v.placa}"
    venc = [f"{i.item} {i.referencia}" for i in v.conformidade if i.status == "VENCIDO"]
    breve = [f"{i.item} {i.referencia} ({'sem dado' if i.status == 'SEM_DADO' else 'vence ' + i.validade.isoformat()})"
             for i in v.conformidade if i.status in ("A_VENCER", "SEM_DADO")]
    t.alertas.avaliar("CONFORMIDADE_VENCIDA", esc, bool(venc), Severidade.CRITICO, f"{tag}: vencido — " + "; ".join(venc), agora, v.id)
    t.alertas.avaliar("CONFORMIDADE_A_VENCER", esc, bool(breve), Severidade.ATENCAO, f"{tag}: " + "; ".join(breve), agora, v.id)


def escalonar(t, agora: datetime) -> None:
    """RF-07: alerta crítico sem ACK sobe na cadeia a cada `escalonamento_min`; sem plantão aberto (ou emergência) sobe já."""
    passo = t.params.escalonamento_min
    for a in t.alertas.alertas.values():
        if a.status != "ABERTO" or a.severidade != Severidade.CRITICO:
            continue
        cadeia = t.cadeias.get(a.regra, CADEIA_PADRAO)
        alvo = int((agora - a.aberto_em).total_seconds() // 60 // passo) if passo > 0 else 0
        if a.regra == "EMERGENCIA":
            alvo = len(cadeia)  # emergência não espera
        elif not t.plantao_aberto:
            alvo = max(alvo, 1)  # sem plantão aberto: o primeiro nível recebe na hora
        alvo = min(alvo, len(cadeia))
        if alvo > a.nivel_escalonamento:
            a.nivel_escalonamento = alvo
            a.historico.append(f"{agora.isoformat()} escalonado para {cadeia[alvo - 1]}")


def abrir_emergencia(t, viagem_id: str, origem: str, autor: str, descricao: str | None = None,
                     numero_onu: str | None = None, classe_risco: str | None = None):
    """RF-23: emergência por botão de pânico do rastreador ou registro manual."""
    from ..domain.modelos import EventoViagem
    v = t.repo.viagens[viagem_id]
    agora = t.clock()
    onu, classe = numero_onu or v.numero_onu, classe_risco or v.classe_risco
    a = t.alertas.avaliar("EMERGENCIA", f"viagem:{v.id}", True, Severidade.CRITICO,
                          f"EMERGÊNCIA #{v.numero} {v.placa} ({origem})" + (f" — {descricao}" if descricao else ""),
                          agora, v.id)
    a.contexto = {"origem": origem, "descricao": descricao, "numero_onu": onu, "classe_risco": classe, "produto": v.produto,
                  "placa": v.placa, "motorista": v.motorista, "lat": v.ultima_lat, "lon": v.ultima_lon,
                  "contatos": t.params.contatos_emergencia, "registrado_por": autor}
    v.eventos.append(EventoViagem(agora, "EMERGENCIA", f"Emergência registrada ({origem}) ONU {onu or '?'} classe {classe or '?'}", autor))
    return a
