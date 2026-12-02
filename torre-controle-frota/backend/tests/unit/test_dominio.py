from datetime import timedelta

import pytest

from app.domain.alertas import MotorAlertas
from app.domain.modelos import Fase, Severidade, Situacao, Snapshot, TransicaoInvalida, Viagem
from app.domain.prazo import eta_so_tempo, quantil, recalcular
from app.services.demo import ROTA_CAN_LEM
from tests.conftest import T0


def viagem(inicio):
    return Viagem("v1", 1, "CAN-LEM", "AAA0A00", "M", ["C1"], inicio,
                  Snapshot(48, 4, 6, 2, 3, "t"))


def test_prazo_contratual_usa_snapshot():
    v = viagem(T0)
    assert v.prazo_contratual_em == T0 + timedelta(hours=52)
    assert v.prazo_ajustado_em == v.prazo_contratual_em


def test_quantil():
    assert quantil([1, 2, 3, 4], 0.5) == 2.5
    assert quantil([5], 0.8) == 5


def test_eta_condicionado_ao_decorrido():
    # decorrido 80 h: só amostras > 80 contam (84, 88, 92, 96)
    p50, p80 = eta_so_tempo(T0, T0 + timedelta(hours=80), ROTA_CAN_LEM)
    assert p50 == T0 + timedelta(hours=90) and p80 > p50


def test_transicoes_validas_e_invalidas():
    v = viagem(T0)
    v.mudar_fase(Fase.EM_TRANSITO, "saiu", "x", T0)
    with pytest.raises(TransicaoInvalida):
        v.mudar_fase(Fase.DOCUMENTADA, "volta", "x", T0)
    v.mudar_fase(Fase.ENTREGUE, "baixa", "x", T0)
    with pytest.raises(TransicaoInvalida):  # ENTREGUE nunca volta
        v.mudar_fase(Fase.EM_TRANSITO, "volta", "x", T0)
    with pytest.raises(TransicaoInvalida):  # motivo obrigatório
        viagem(T0).mudar_fase(Fase.EM_TRANSITO, " ", "x", T0)


def test_situacao_atrasada_nao_volta():
    v = viagem(T0)
    recalcular(v, ROTA_CAN_LEM, T0 + timedelta(hours=53))
    assert v.calculo.situacao == Situacao.ATRASADA
    recalcular(v, ROTA_CAN_LEM, T0 + timedelta(hours=10))
    assert v.calculo.situacao == Situacao.ATRASADA


def test_histerese_do_risco():
    v = viagem(T0)
    recalcular(v, ROTA_CAN_LEM, T0 + timedelta(hours=1))
    assert v.calculo.situacao == Situacao.EM_RISCO  # P80 do histórico (~92 h) > 52 − 6
    # força ETA bom: rota com histórico curto
    from app.domain.modelos import Rota
    curta = Rota("X", "a", "b", 48, 4, (20.0, 21.0, 22.0))
    for _ in range(2):
        recalcular(v, curta, T0 + timedelta(hours=1))
        assert v.calculo.situacao == Situacao.EM_RISCO  # ainda confirmando
    recalcular(v, curta, T0 + timedelta(hours=1))
    assert v.calculo.situacao == Situacao.NO_PRAZO


def test_alerta_um_aberto_por_regra_escopo_e_escalada():
    m = MotorAlertas(3)
    a = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0)
    b = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.CRITICO, "x", T0)
    assert a is b and len(m.alertas) == 1 and a.severidade == Severidade.CRITICO


def test_auto_resolve_e_reabertura():
    m = MotorAlertas(2)
    a = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0)
    for _ in range(2):
        m.avaliar("RISCO_ATRASO", "viagem:1", False, Severidade.ATENCAO, "x", T0)
    assert a.status == "RESOLVIDO"
    n = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0)
    assert n is not a and len(m.alertas) == 2


def test_alerta_sem_auto_resolve_espera_pessoa():
    m = MotorAlertas(1)
    a = m.avaliar("PRAZO_ESTOURADO", "viagem:1", True, Severidade.CRITICO, "x", T0)
    m.avaliar("PRAZO_ESTOURADO", "viagem:1", False, Severidade.CRITICO, "x", T0)
    assert a.status == "ABERTO" and not a.condicao_ativa
    with pytest.raises(ValueError):
        m.resolver(a.id, "", "u", T0)
    m.resolver(a.id, "tratado", "u", T0)
    assert a.status == "RESOLVIDO"
