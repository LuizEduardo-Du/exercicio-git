from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.cascata import SEGMENTOS, calcular_cascata
from app.domain.geo import Corredor, distancia_m
from app.domain.gps import Local, Macro, Parada, Posicao
from app.domain.modelos import Fase, Parametros, Snapshot, TransicaoInvalida, Viagem
from app.domain.paradas import aplicar_orcamento_descanso, classificar_automatica, detectar_paradas, reconciliar
from app.services.gps import reclassificar_manual

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
P = Parametros()
M = timedelta(minutes=1)


def pos(min_, lat=-12.0, lon=-40.0, vel=0.0):
    return Posicao(T0 + min_ * M, lat, lon, vel)


def rodando(ini, fim, passo=3):  # ~60 km/h para leste: 0,0092° de longitude ≈ 1 km
    return [pos(m, lon=-40.0 + m * 0.0092 / 0.6 * 0.1, vel=60) for m in range(ini, fim, passo)]


def parado(ini, fim, lat=-12.5, lon=-41.0, passo=3):
    return [pos(m, lat + ((m % 5) - 2) * 1e-5, lon + ((m % 3) - 1) * 1e-5) for m in range(ini, fim, passo)]


# ---------------------------------------------------------------- geometria
def test_distancia_e_corredor():
    assert 110_000 < distancia_m(0, 0, 1, 0) < 112_000
    c = Corredor(((0.0, 0.0), (0.0, 1.0), (1.0, 1.0)))
    assert c.comprimento_km == pytest.approx(222.4, abs=1)
    km, desvio = c.progresso_km(0.0, 0.5)
    assert km == pytest.approx(55.6, abs=0.5) and desvio < 0.01
    lat, lon = c.ponto_em_km(111.2)
    assert lat == pytest.approx(0.0, abs=0.01) and lon == pytest.approx(1.0, abs=0.01)
    assert c.ponto_em_km(10_000) == (1.0, 1.0)  # além do fim: ponto final


# ---------------------------------------------------------------- detecção
def test_detecta_uma_parada_no_meio_da_viagem():
    dados = rodando(0, 60) + parado(60, 150) + [pos(m, lon=-41.0 + (m - 150) * 0.01, lat=-12.5, vel=60) for m in range(153, 200, 3)]
    d = detectar_paradas(dados, [], P, T0 + 400 * M)
    assert len(d) == 1
    assert d[0].inicio_em == T0 + 60 * M and d[0].fim_em is not None and (d[0].fim_em - d[0].inicio_em) >= 80 * M


def test_ruido_isolado_nao_divide_nem_cria_parada():
    ruido = [Posicao(T0 + 90 * M, -12.5 + 0.03, -41.0, 80.0)]  # ponto ruim a ~3 km, com velocidade alta
    dados = sorted(parado(60, 150) + ruido, key=lambda x: x.t)
    d = detectar_paradas(dados, [], P, T0 + 400 * M)
    assert len(d) == 1                                         # o ruído não encerrou a parada
    assert detectar_paradas(rodando(0, 60) + ruido, [], P, T0 + 400 * M) == []  # nem criou uma


def test_parada_curta_e_ignorada():
    assert detectar_paradas(parado(0, 12), [], P, T0 + 60 * M) == []


def test_parada_aberta_x_fechada_pelo_sinal():
    dados = parado(0, 60)
    assert detectar_paradas(dados, [], P, T0 + 65 * M)[0].fim_em is None          # sinal recente: em andamento
    assert detectar_paradas(dados, [], P, T0 + 300 * M)[0].fim_em is not None     # sem sinal há horas: fecha no último ponto


def test_posicoes_fora_de_ordem_dao_o_mesmo_resultado():
    dados = rodando(0, 60) + parado(60, 150)
    a = detectar_paradas(dados, [], P, T0 + 400 * M)
    b = detectar_paradas(list(reversed(dados)), [], P, T0 + 400 * M)
    assert [(x.inicio_em, x.fim_em) for x in a] == [(x.inicio_em, x.fim_em) for x in b]


def test_macro_e_anexada_a_parada():
    d = detectar_paradas(parado(0, 60), [Macro(T0 + 2 * M, "FISCALIZACAO")], P, T0 + 400 * M)
    assert d[0].macro == "FISCALIZACAO"


# ---------------------------------------------------------------- classificação
def parada(dur_min, lat=-12.5, lon=-41.0, obs=None):
    return Parada("p1", T0, T0 + dur_min * M, lat, lon, observacao=obs)


LOCAIS = [Local("b", "Base", "BASE", -12.0, -38.0, 500), Local("c", "Cliente", "CLIENTE", -12.0, -45.0, 500),
          Local("f", "Posto Fiscal", "POSTO_FISCAL", -12.4, -41.7, 400), Local("p", "Posto", "POSTO", -12.5, -40.3, 400, True),
          Local("pp", "Ponto", "PONTO_PARADA", -12.2, -43.2, 400, True)]


@pytest.mark.parametrize("lat,lon,dur,mov,cat,mot", [
    (-12.0, -38.0, 300, 0, "PENDENTE", "ESPERA_ORIGEM"),            # base: medido, não imputado
    (-12.0, -45.0, 120, 0, "ORCADA", "DESCARGA"),
    (-12.4, -41.7, 40, 0, "EXTRAORDINARIA_JUSTIFICADA", "FISCALIZACAO"),
    (-12.5, -40.3, 20, 0, "ORCADA", "ABASTECIMENTO"),
    (-12.5, -40.3, 60, 0, "ORCADA", "REFEICAO"),
    (-12.2, -43.2, 700, 0, "ORCADA", "DESCANSO_INTERJORNADA"),
    (-11.0, -41.0, 700, 0, "ORCADA", "DESCANSO_INTERJORNADA"),       # fora de local: 11 h seguidas = descanso
    (-11.0, -41.0, 45, 200, "ORCADA", "PAUSA_DIRECAO"),
    (-11.0, -41.0, 45, 30, "PENDENTE", None),                        # pouca direção antes: não é pausa
    (-11.0, -41.0, 120, 200, "PENDENTE", None),                      # longa demais, sem motivo: humano decide
])
def test_classificacao_automatica(lat, lon, dur, mov, cat, mot):
    par = parada(dur, lat, lon)
    classificar_automatica(par, LOCAIS, P, T0 + 1000 * M, mov)
    assert (par.categoria, par.motivo) == (cat, mot)


def test_macro_vence_o_local_e_manual_nunca_e_sobrescrita():
    par = parada(40, -12.0, -38.0, obs="macro:PANE")
    classificar_automatica(par, LOCAIS, P, T0 + 1000 * M, 0)
    assert (par.categoria, par.motivo, par.classificado_por) == ("EXTRAORDINARIA_JUSTIFICADA", "PANE", "MACRO")
    par.classificado_por, par.categoria, par.motivo = "PLANTONISTA", "NAO_JUSTIFICADA", "OUTRO"
    classificar_automatica(par, LOCAIS, P, T0 + 1000 * M, 0)
    assert par.categoria == "NAO_JUSTIFICADA"


def mk(i, ini_h, dur_h, cat="PENDENTE", mot=None):
    a = T0 + timedelta(hours=ini_h)
    return Parada(f"p{i}", a, a + timedelta(hours=dur_h), -12, -41, cat, mot)


def test_descanso_excedente_herda_a_categoria_da_causa():
    fila = mk(1, 0, 4, "EXTRAORDINARIA_JUSTIFICADA", "FILA_CLIENTE")
    d1, d2 = mk(2, 5, 11, mot="DESCANSO_INTERJORNADA"), mk(3, 30, 11, mot="DESCANSO_INTERJORNADA")
    aplicar_orcamento_descanso([fila, d1, d2], P)
    assert d1.categoria == "ORCADA" and d1.causa_parada_id is None
    assert d2.categoria == "EXTRAORDINARIA_JUSTIFICADA" and d2.causa_parada_id == "p1"   # §10.2


def test_descanso_excedente_sem_causa_fica_pendente():
    d1, d2 = mk(1, 0, 11, mot="DESCANSO_INTERJORNADA"), mk(2, 30, 11, mot="DESCANSO_INTERJORNADA")
    aplicar_orcamento_descanso([d1, d2], P)
    assert (d1.categoria, d2.categoria) == ("ORCADA", "PENDENTE")


def test_reconciliar_preserva_id_e_classificacao_manual():
    velha = Parada("keep", T0, T0 + 30 * M, -12.5, -41.0, "NAO_JUSTIFICADA", "OUTRO", classificado_por="PLANTONISTA")
    sumiu = Parada("gone", T0 + 500 * M, T0 + 560 * M, -12, -41)
    det = detectar_paradas(parado(0, 60), [], P, T0 + 900 * M)   # agora a parada tem 57 min (chegou posição antiga)
    final, removidos = reconciliar([velha, sumiu], det, T0 - 1 * timedelta(hours=1))
    assert removidos == ["gone"] and [x.id for x in final] == ["keep"]
    assert final[0].categoria == "NAO_JUSTIFICADA" and final[0].duracao_min(T0 + 900 * M) >= 50


def test_classificacao_manual_valida_categoria_e_motivo():
    v = Viagem("v", 1, "r", "AAA0A00", "M", ["C"], T0, Snapshot(48, 4, 6, 2, 3, "t"))
    v.paradas = [mk(1, 1, 1)]
    with pytest.raises(TransicaoInvalida):
        reclassificar_manual(v, "p1", "ORCADA", "FISCALIZACAO", None, "u", T0)   # motivo incompatível
    with pytest.raises(TransicaoInvalida):
        reclassificar_manual(v, "p1", "XYZ", "OUTRO", None, "u", T0)
    reclassificar_manual(v, "p1", "EXTRAORDINARIA_JUSTIFICADA", "FISCALIZACAO", "blitz", "u", T0)
    assert v.paradas[0].manual and v.version == 2


def test_prazo_ajustado_soma_extraordinarias():  # RF-03: 3 h de fiscalização justificada ⇒ ajustado +3 h
    v = Viagem("v", 1, "r", "AAA0A00", "M", ["C"], T0, Snapshot(48, 4, 6, 2, 3, "t"))
    v.paradas = [mk(1, 2, 3, "EXTRAORDINARIA_JUSTIFICADA", "FISCALIZACAO"), mk(2, 10, 2, "ORCADA", "REFEICAO")]
    assert v.prazo_ajustado_em == v.prazo_contratual_em + timedelta(hours=3)


# ---------------------------------------------------------------- cascata
def viagem_com(paradas, saida_h, chegada_h, fim_h, ativa=False):
    v = Viagem("v", 1, "r", "AAA0A00", "M", ["C"], T0, Snapshot(48, 4, 6, 2, 3, "t"))
    v.paradas, v.fase = paradas, Fase.ENTREGUE if not ativa else Fase.NO_DESTINO
    v.saida_origem_em = T0 + timedelta(hours=saida_h) if saida_h is not None else None
    v.chegada_destino_em = T0 + timedelta(hours=chegada_h) if chegada_h is not None else None
    v.chegada_em = T0 + timedelta(hours=fim_h)
    return v


def test_cascata_exemplo():
    ps = [mk(1, 0, 3, "PENDENTE", "ESPERA_ORIGEM"), mk(2, 8, 1, "ORCADA", "REFEICAO"),
          mk(3, 10, 2, "EXTRAORDINARIA_JUSTIFICADA", "FISCALIZACAO"), mk(4, 12, 1, "PENDENTE"),
          mk(5, 30, 2, "ORCADA", "FILA_CLIENTE")]
    ps[4].motivo = "FILA_CLIENTE"
    c = calcular_cascata(viagem_com(ps, 3, 24, 34), T0 + timedelta(hours=40))
    s = c.segmentos
    assert s["PATIO_ORIGEM"] == pytest.approx(3) and s["ORCADO"] == pytest.approx(1)
    assert s["EXTRAORDINARIO"] == pytest.approx(2) and c.extraordinarias == {"FISCALIZACAO": pytest.approx(2)}
    assert s["PENDENTE"] == pytest.approx(1) and s["DIRECAO"] == pytest.approx(21 - 4)
    assert s["FILA_DESTINO"] == pytest.approx(2) and s["DESCARGA"] == pytest.approx(8)
    assert c.soma_h() == pytest.approx(c.total_h) == pytest.approx(34)
    assert c.cobertura_pct == pytest.approx(100 * (1 - 1 / 4))


def test_cascata_viagem_que_nao_saiu_e_toda_patio():
    v = viagem_com([], None, None, 5, ativa=True)
    v.chegada_em = None
    c = calcular_cascata(v, T0 + timedelta(hours=5))
    assert c.segmentos["PATIO_ORIGEM"] == pytest.approx(5) and c.incompleta and c.soma_h() == pytest.approx(5)


@settings(max_examples=200, deadline=None)
@given(saida=st.floats(0, 30), rodar=st.floats(0, 60), destino=st.floats(0, 40),
       cortes=st.lists(st.tuples(st.floats(0, 130), st.floats(0.05, 12), st.sampled_from(CATEGORIAS := ["ORCADA", "EXTRAORDINARIA_JUSTIFICADA", "NAO_JUSTIFICADA", "PENDENTE"])), max_size=8))
def test_propriedade_soma_da_cascata_e_o_lead_time(saida, rodar, destino, cortes):
    """Invariante (RF-19): a soma dos segmentos é SEMPRE o lead time total, mesmo com paradas sobrepostas ou fora da janela."""
    ps = [mk(i, ini, dur, cat, "FILA_CLIENTE" if i % 3 == 0 else "OUTRO") for i, (ini, dur, cat) in enumerate(cortes)]
    v = viagem_com(ps, saida, saida + rodar, saida + rodar + destino)
    c = calcular_cascata(v, T0 + timedelta(hours=200))
    assert c.soma_h() == pytest.approx(c.total_h, abs=1e-6)
    assert all(x >= -1e-9 for x in c.segmentos.values()) and set(c.segmentos) == set(SEGMENTOS)
