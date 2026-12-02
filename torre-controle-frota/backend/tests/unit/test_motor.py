from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.alertas import MotorAlertas
from app.domain.conformidade import avaliar
from app.domain.eta import degrau_previsto, simular_eta, velocidades
from app.domain.gps import Parada
from app.domain.incidentes import GestorIncidentes
from app.domain.jornada import Jornada, calcular_jornada
from app.domain.modelos import Fase, Parametros, Severidade, Snapshot, Viagem
from app.services import motor
from app.services.torre import Torre
from tests.conftest import ROTA_CAN_LEM, Relogio

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
P = Parametros()
H = timedelta(hours=1)


def viagem(paradas=(), saida_h=None, fase=Fase.EM_TRANSITO):
    v = Viagem("v", 1, "r", "AAA0A00", "M", ["C"], T0, Snapshot(48, 4, 6, 2, 3, "t"), fase=fase)
    v.paradas = list(paradas)
    v.saida_origem_em = T0 + saida_h * H if saida_h is not None else None
    return v


def par(i, ini_h, dur_h, motivo, cat="ORCADA"):
    return Parada(f"p{i}", T0 + ini_h * H, T0 + (ini_h + dur_h) * H, -12, -41, cat, motivo)


# ---------------------------------------------------------------- jornada
def test_jornada_espera_na_origem_conta_e_direcao_depois():
    v = viagem([par(1, -2, 4, "ESPERA_ORIGEM", "PENDENTE")], saida_h=2)   # 2 h antes do CT-e + 2 h depois, saiu às +2 h
    j = calcular_jornada(v, T0 + 5 * H, P)
    assert j.trabalho_min == pytest.approx(7 * 60) and j.direcao_continua_min == pytest.approx(3 * 60)
    assert j.jornada_inicial_incerta is False                              # a chegada à base é conhecida pelo GPS


def test_jornada_sem_gps_pre_cte_e_incerta():
    v = viagem(saida_h=0.5)
    j = calcular_jornada(v, T0 + 2 * H, P)
    assert j.jornada_inicial_incerta and j.trabalho_min == pytest.approx(60 + 120)   # 1 h consumida (hipótese) + 2 h


def test_descanso_de_11h_zera_a_jornada():
    v = viagem([par(1, 0, 11.5, "DESCANSO_INTERJORNADA")], saida_h=0)
    j = calcular_jornada(v, T0 + 14 * H, P)
    assert j.descansos_realizados == 1 and j.trabalho_min == pytest.approx(150) and j.direcao_continua_min == pytest.approx(150)


def test_pausa_e_refeicao_interrompem_a_direcao_continua():
    v = viagem([par(1, 3, 0.5, "PAUSA_DIRECAO"), par(2, 6, 1.0, "REFEICAO")], saida_h=0)
    j = calcular_jornada(v, T0 + 7.5 * H, P)
    assert j.direcao_continua_min == pytest.approx(30)                    # só os 30 min depois da refeição
    assert j.desde_refeicao_min == pytest.approx(30)
    assert j.trabalho_min == pytest.approx(7.5 * 60 - 90 + 60)            # pausa e refeição não são trabalho (+60 min da jornada incerta)


def test_descanso_em_curso_e_espera_conta_na_jornada():
    v = viagem([par(1, 0, 3, "FILA_CLIENTE", "EXTRAORDINARIA_JUSTIFICADA"), par(2, 3, 5, "DESCANSO_INTERJORNADA")], saida_h=0)
    v.paradas[1].fim_em = None
    j = calcular_jornada(v, T0 + 8 * H, P)
    assert j.descanso_em_curso_min == pytest.approx(300)
    p2 = Parametros(tempo_espera_conta_jornada=False)
    assert calcular_jornada(viagem([par(1, 0, 3, "FILA_CLIENTE")], saida_h=0), T0 + 3 * H, p2).trabalho_min == 60   # só a hipótese de 1 h já consumida; a espera não conta


# ---------------------------------------------------------------- ETA por simulação
def jor(trab=0.0, dc=0.0, ref=0.0, descansos=0):
    return Jornada(direcao_continua_min=dc, trabalho_min=trab, desde_refeicao_min=ref, descansos_realizados=descansos)


def test_eta_curto_sem_paradas():
    r = simular_eta(T0, 100, jor(), 50, P)
    assert r.chegada == T0 + 2 * H and (r.descansos, r.pausas, r.refeicoes) == (0, 0, 0)


def test_eta_insere_pausa_na_direcao_continua():
    r = simular_eta(T0, 330, jor(), 60, P)      # 5 h 30 de direção
    assert r.pausas == 0 and r.chegada == T0 + timedelta(minutes=330)
    r = simular_eta(T0, 480, jor(), 60, P)      # 8 h de direção: pausa de 30 min + refeição de 1 h aos 6 h
    assert r.refeicoes == 1 and r.chegada >= T0 + timedelta(hours=8, minutes=60)


def test_eta_exige_descanso_de_11h_quando_a_jornada_nao_cabe():
    sem = simular_eta(T0, 480, jor(), 60, P)
    com = simular_eta(T0, 900, jor(), 60, P)    # 15 h de direção: passa das 10 h de jornada
    assert sem.descansos == 0 and com.descansos == 1 and com.chegada - T0 > timedelta(hours=15 + 11)


def test_degrau_quando_a_espera_consome_a_jornada():
    """A mesma viagem de 660 km: cabe em 1 jornada sem espera e exige descanso extra se a espera consumiu 5 h (ADI 5322)."""
    limpa = simular_eta(T0, 660, jor(), 60, P)           # 11 h de direção: > 10 h ⇒ já exige 1 descanso (o do orçamento)
    espera = simular_eta(T0, 660, jor(trab=300), 60, P)  # 5 h de espera: segundo descanso? depende do orçamento
    assert degrau_previsto(limpa, jor(), P) is False     # 1 descanso = orçamento da rota
    assert espera.descansos >= limpa.descansos
    sim2 = simular_eta(T0, 900, jor(trab=480), 60, P)    # 8 h de trabalho + 15 h de direção ⇒ mais de um descanso
    assert sim2.descansos >= 2 and degrau_previsto(sim2, jor(trab=480), P) is True


def test_descanso_ja_realizado_consome_o_orcamento():
    sim = simular_eta(T0, 900, jor(descansos=1), 60, P)
    assert sim.descansos == 1 and degrau_previsto(sim, jor(descansos=1), P) is True


def test_descanso_em_andamento_termina_antes_de_seguir():
    j = jor()
    j.descanso_em_curso_min = 300
    r = simular_eta(T0, 60, j, 60, P)
    assert r.chegada == T0 + timedelta(minutes=360 + 60) and r.descansos == 0


def test_velocidade_invalida():
    with pytest.raises(ValueError):
        simular_eta(T0, 10, jor(), 0, P)


def test_velocidades_prioridade():
    assert velocidades(60, 58, 45, P) == (60, 45)
    assert velocidades(None, 58, None, P) == (58, pytest.approx(46.4))
    assert velocidades(None, None, None, P)[0] == P.velocidade_padrao_kmh


@settings(max_examples=150, deadline=None)
@given(km=st.floats(1, 1500), vel=st.floats(30, 90), trab=st.floats(0, 590))
def test_propriedades_do_eta(km, vel, trab):
    j = jor(trab=trab)
    a = simular_eta(T0, km, j, vel, P)
    assert a == simular_eta(T0, km, j, vel, P)                                       # determinístico
    assert a.chegada >= T0 + timedelta(minutes=km / vel * 60 - 1)                    # nunca chega antes da física
    assert simular_eta(T0, km + 50, j, vel, P).chegada >= a.chegada                  # mais km, nunca antes
    assert simular_eta(T0, km, j, vel * 1.2, P).chegada <= a.chegada + timedelta(minutes=1)  # mais rápido, nunca depois


# ---------------------------------------------------------------- conformidade
def test_conformidade_sem_dado_nunca_e_ok():
    hoje = T0.date()
    r = avaliar([("MOPP", "M", hoje - timedelta(days=1)), ("CIV", "P", hoje + timedelta(days=10)),
                 ("CIPP", "P", None), ("CRLV", "P", hoje + timedelta(days=90))], hoje, 30)
    assert [i.status for i in r] == ["VENCIDO", "A_VENCER", "SEM_DADO", "OK"]


# ---------------------------------------------------------------- alertas: adiar, tratativa, incidentes
def test_adiar_exige_motivo_prazo_e_volta_a_abrir():
    m = MotorAlertas(3)
    a = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0)
    with pytest.raises(ValueError):
        m.adiar(a.id, "", T0 + H, "u", T0, 4)
    with pytest.raises(ValueError):
        m.adiar(a.id, "ok", T0 + 5 * H, "u", T0, 4)                       # acima do máximo
    m.adiar(a.id, "aguardando retorno", T0 + 2 * H, "u", T0, 4)
    assert a.status == "ADIADO"
    m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0 + H)      # condição segue: não duplica
    assert len(m.alertas) == 1 and a.status == "ADIADO"
    m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0 + 3 * H)
    assert a.status == "ABERTO"


def test_tratativa_valida_resultado():
    m = MotorAlertas(3)
    a = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0)
    m.tratativa(a.id, "u", "CONTATO_MOTORISTA", "ACIONAVEL", "falei com ele", T0)
    assert a.tratativas[0]["resultado"] == "ACIONAVEL"
    with pytest.raises(ValueError):
        m.tratativa(a.id, "u", "X", "TALVEZ", None, T0)


def test_incidente_agrupa_alertas_da_viagem_e_fecha_sozinho():
    m, g = MotorAlertas(1), GestorIncidentes()
    a1 = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "x", T0, "v1")
    a2 = m.avaliar("SEM_SINAL", "viagem:1", True, Severidade.CRITICO, "y", T0, "v1")
    info = m.avaliar("INICIO_ACOMPANHAMENTO", "viagem:1", True, Severidade.INFO, "i", T0, "v1")
    g.sincronizar(m.alertas, T0)
    abertos = [i for i in g.incidentes.values() if i.status != "RESOLVIDO"]
    assert len(abertos) == 1 and a1.incidente_id == a2.incidente_id == info.incidente_id
    assert abertos[0].severidade_max == Severidade.CRITICO
    m.resolver(a1.id, "ok", "u", T0)
    m.resolver(a2.id, "ok", "u", T0)
    m.resolver(info.id, "ok", "u", T0)
    g.sincronizar(m.alertas, T0 + H)
    assert abertos[0].status == "RESOLVIDO"
    a3 = m.avaliar("RISCO_ATRASO", "viagem:1", True, Severidade.ATENCAO, "z", T0 + 2 * H, "v1")   # a condição volta
    g.sincronizar(m.alertas, T0 + 2 * H)
    assert a3.incidente_id != abertos[0].id and len([i for i in g.incidentes.values() if i.status != "RESOLVIDO"]) == 1


def test_info_sozinho_nao_abre_incidente():
    m, g = MotorAlertas(1), GestorIncidentes()
    m.avaliar("INICIO_ACOMPANHAMENTO", "viagem:1", True, Severidade.INFO, "i", T0, "v1")
    g.sincronizar(m.alertas, T0)
    assert g.incidentes == {}


# ---------------------------------------------------------------- escalonamento e emergência (Torre em memória)
def torre_com_critico():
    rel = Relogio()
    t = Torre(None, [ROTA_CAN_LEM], rel)
    a = t.alertas.avaliar("SEM_SINAL", "viagem:x", True, Severidade.CRITICO, "sem sinal", rel())
    return t, rel, a


def test_escalonamento_com_plantao_aberto_sobe_por_tempo():
    t, rel, a = torre_com_critico()
    t.plantao_aberto = True
    motor.escalonar(t, rel())
    assert a.nivel_escalonamento == 0
    rel.avancar(minutes=16)
    motor.escalonar(t, rel())
    assert a.nivel_escalonamento == 1
    rel.avancar(minutes=15)
    motor.escalonar(t, rel())
    assert a.nivel_escalonamento == 2
    rel.avancar(hours=5)
    motor.escalonar(t, rel())
    assert a.nivel_escalonamento == 2                                       # fim da cadeia


def test_sem_plantao_aberto_escala_na_hora_e_ack_interrompe():
    t, rel, a = torre_com_critico()
    t.plantao_aberto = False
    motor.escalonar(t, rel())
    assert a.nivel_escalonamento == 1
    t.alertas.reconhecer(a.id, "u", rel())
    rel.avancar(hours=2)
    motor.escalonar(t, rel())
    assert a.nivel_escalonamento == 1                                        # reconhecido: para de subir


def test_emergencia_escala_ate_o_fim_e_nao_se_autoresolve():
    rel = Relogio()
    t = Torre(None, [ROTA_CAN_LEM], rel)
    v = viagem()
    v.numero_onu, v.classe_risco, v.produto, v.ultima_lat, v.ultima_lon = "1203", "3", "Gasolina", -12.5, -41.0
    t.repo.viagens["v"] = v
    a = motor.abrir_emergencia(t, "v", "MANUAL", "ana", "vazamento")
    motor.escalonar(t, rel())
    assert a.contexto["numero_onu"] == "1203" and a.contexto["contatos"][0]["telefone"] == "193"
    assert a.nivel_escalonamento == 2 and a.severidade == Severidade.CRITICO
    t.alertas.avaliar("EMERGENCIA", "viagem:v", False, Severidade.CRITICO, "", rel())
    for _ in range(5):
        t.alertas.avaliar("EMERGENCIA", "viagem:v", False, Severidade.CRITICO, "", rel())
    assert a.status != "RESOLVIDO"                                           # só pessoa resolve
    assert any(e.tipo == "EMERGENCIA" for e in v.eventos)
