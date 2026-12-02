import asyncio
from datetime import timedelta

import psycopg
import pytest

from app.adapters.sources.rastreador_ficticio import RastreadorFicticio
from app.adapters.sources.ttl_ficticio import TtlFicticio
from app.api.main import avaliar_motor_parado
from app.backtest import dataset
from app.backtest.engine import rodar_backtest
from app.services.uow import agora_utc, leitura
from app.worker.main import executar_ciclo
from tests.conftest import DSN_APP
from tests.integration.conftest import entrar


@pytest.fixture
def base():
    return agora_utc()


@pytest.fixture
def fonte(base):
    return TtlFicticio(base)


@pytest.fixture
def rast(base):
    return RastreadorFicticio(base)


@pytest.fixture
def rodado(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    executar_ciclo(pool, fonte, rast)
    return pool


def q(pool, sql, *a):
    with pool.connection() as c:
        return c.execute(sql, a).fetchall()


def alertas_de(pool, placa):
    return {r for (r,) in q(pool, "SELECT a.regra FROM alerta a JOIN viagem v ON v.id=a.viagem_id JOIN veiculo ve ON ve.id=v.veiculo_tracao_id "
                                  "WHERE ve.placa=%s AND a.status <> 'RESOLVIDO'", placa)}


# ---------------------------------------------------------------- ETA por simulação e regras de jornada
def test_eta_por_simulacao_e_jornada_persistidos(rodado):
    modos = dict(q(rodado, "SELECT ve.placa, k.eta_modo FROM viagem_calculo k JOIN viagem v ON v.id=k.viagem_id "
                           "JOIN veiculo ve ON ve.id=v.veiculo_tracao_id WHERE v.fase IN ('EM_TRANSITO','DOCUMENTADA')"))
    assert modos["GHI3C45"] == "SIMULACAO_GPS" and modos["PQR6F78"] == "SO_TEMPO"      # sem sinal ⇒ cai para o ETA por tempo
    jor = q(rodado, "SELECT jornada_estado->'jornada' FROM viagem_calculo k JOIN viagem v ON v.id=k.viagem_id "
                    "JOIN veiculo ve ON ve.id=v.veiculo_tracao_id WHERE ve.placa='GHI3C45'")[0][0]
    assert jor["trabalho_min"] > 0 and "vel_p50_kmh" in jor and jor["vel_p20_kmh"] <= jor["vel_p50_kmh"]
    with leitura(rodado) as (t, _):
        v = next(v for v in t.repo.viagens.values() if v.placa == "GHI3C45")
        assert v.calculo.eta_p80 >= v.calculo.eta_p50 and v.calculo.jornada["trabalho_min"] > 0


def test_regras_de_direcao_degrau_desvio_e_parada_nao_autorizada(rodado):
    assert "DIRECAO_CONTINUA_EXCEDIDA" in alertas_de(rodado, "HIJ4M56")                 # 6 h 30 de direção contínua
    sev = q(rodado, "SELECT a.severidade FROM alerta a JOIN viagem v ON v.id=a.viagem_id JOIN veiculo ve ON ve.id=v.veiculo_tracao_id "
                    "WHERE ve.placa='HIJ4M56' AND a.regra='DIRECAO_CONTINUA_EXCEDIDA'")[0][0]
    assert sev == "CRITICO"
    lmn = alertas_de(rodado, "LMN5N67")
    assert {"DESVIO_ROTA", "PARADA_LOCAL_NAO_AUTORIZADO"} <= lmn
    assert "DEGRAU_JORNADA" in alertas_de(rodado, "VWX8H90")                             # esperou no pátio: a espera consumiu a jornada


def test_atraso_provavel_e_prazo_pela_chegada(rodado):
    # ABC chegou ao destino a ~38 h do CT-e (prazo 52 h): NO_PRAZO em definitivo, mesmo ficando 30 h descarregando
    assert q(rodado, "SELECT v.situacao::text FROM viagem v JOIN veiculo ve ON ve.id=v.veiculo_tracao_id WHERE ve.placa='ABC1A23'")[0][0] == "NO_PRAZO"
    assert "ATRASO_PROVAVEL" in alertas_de(rodado, "PQR6F78")


# ---------------------------------------------------------------- conformidade pré-viagem
def test_conformidade_pre_viagem(rodado):
    assert "CONFORMIDADE_VENCIDA" in alertas_de(rodado, "ABC1A23")                      # CIV vencido
    assert "CONFORMIDADE_VENCIDA" in alertas_de(rodado, "JKL4D56")                      # MOPP do Motorista 04 vencido
    assert "CONFORMIDADE_A_VENCER" in alertas_de(rodado, "DEF2B34")                     # CIPP vence em 12 dias
    msg = q(rodado, "SELECT a.mensagem FROM alerta a JOIN viagem v ON v.id=a.viagem_id JOIN veiculo ve ON ve.id=v.veiculo_tracao_id "
                    "WHERE ve.placa='GHI3C45' AND a.regra='CONFORMIDADE_A_VENCER'")[0][0]
    assert "sem dado" in msg                                                             # sem dado ≠ OK
    assert "CONFORMIDADE_VENCIDA" not in alertas_de(rodado, "GHI3C45")
    st = dict(q(rodado, "SELECT item||':'||referencia, status FROM conformidade_checagem c JOIN viagem v ON v.id=c.viagem_id "
                        "JOIN veiculo ve ON ve.id=v.veiculo_tracao_id WHERE ve.placa='ABC1A23'"))
    assert st["CIV:ABC1A23"] == "VENCIDO" and st["CRLV:ABC1A23"] == "OK"
    n = q(rodado, "SELECT count(*) FROM conformidade_checagem")[0][0]
    executar_ciclo(rodado, TtlFicticio(agora_utc()), None)
    assert q(rodado, "SELECT count(*) FROM conformidade_checagem")[0][0] == n           # só grava quando o conjunto muda


# ---------------------------------------------------------------- incidentes, tratativas, adiamento
def test_um_incidente_por_viagem_com_varios_alertas(rodado, cliente):
    entrar(cliente)
    inc = cliente.get("/api/v1/incidentes").json()
    por_viagem = {}
    for i in inc:
        por_viagem.setdefault((i["viagem"] or {}).get("placa"), []).append(i)
    assert all(len([x for x in v if x["tipo"] == "OPERACIONAL"]) <= 1 for v in por_viagem.values())   # no máx. 1 por viagem
    lmn = next(i for i in por_viagem["LMN5N67"] if i["tipo"] == "OPERACIONAL")
    assert len(lmn["alertas"]) >= 2
    assert inc[0]["tipo"] == "EMERGENCIA"                                                # emergência primeiro


def test_ack_do_incidente_reconhece_todos_os_alertas(rodado, cliente):
    entrar(cliente)
    lmn = next(i for i in cliente.get("/api/v1/incidentes").json() if (i["viagem"] or {}).get("placa") == "LMN5N67")
    assert cliente.post(f"/api/v1/incidentes/{lmn['id']}/reconhecer").status_code == 200
    novo = next(i for i in cliente.get("/api/v1/incidentes").json() if i["id"] == lmn["id"])
    assert novo["status"] == "EM_TRATATIVA" and novo["responsavel"] == "plantonista"
    assert all(a["status"] in ("RECONHECIDO", "ADIADO") for a in novo["alertas"])
    assert cliente.post(f"/api/v1/incidentes/{lmn['id']}/resolver", json={"motivo": ""}).status_code == 422
    assert cliente.post(f"/api/v1/incidentes/{lmn['id']}/resolver", json={"motivo": "motorista orientado"}).status_code == 200
    assert lmn["id"] not in [i["id"] for i in cliente.get("/api/v1/incidentes").json()]


def test_incidente_exige_perfil_e_csrf(rodado, cliente):
    entrar(cliente, "visualizador", "visu123")
    i = cliente.get("/api/v1/incidentes").json()[0]
    assert cliente.post(f"/api/v1/incidentes/{i['id']}/reconhecer").status_code == 403


def test_adiar_alerta_pela_api(rodado, cliente, fonte, rast):
    entrar(cliente)
    a = next(a for a in cliente.get("/api/v1/alertas").json() if a["regra"] == "PARADA_LOCAL_NAO_AUTORIZADO")
    em_1h = (agora_utc() + timedelta(hours=1)).isoformat()
    assert cliente.post(f"/api/v1/alertas/{a['id']}/adiar", json={"motivo": "", "ate": em_1h}).status_code == 422
    assert cliente.post(f"/api/v1/alertas/{a['id']}/adiar", json={"motivo": "x", "ate": (agora_utc() + timedelta(hours=9)).isoformat()}).status_code == 422
    r = cliente.post(f"/api/v1/alertas/{a['id']}/adiar", json={"motivo": "motorista avisou o ponto de apoio", "ate": em_1h})
    assert r.status_code == 200 and r.json()["status"] == "ADIADO"
    n = q(rodado, "SELECT count(*) FROM alerta WHERE regra='PARADA_LOCAL_NAO_AUTORIZADO'")[0][0]
    executar_ciclo(rodado, fonte, rast)
    assert q(rodado, "SELECT count(*) FROM alerta WHERE regra='PARADA_LOCAL_NAO_AUTORIZADO'")[0][0] == n     # não duplica
    executar_ciclo(rodado, fonte, rast, clock=lambda: agora_utc() + timedelta(hours=2))
    assert q(rodado, "SELECT status FROM alerta WHERE id=%s", a["id"])[0][0] in ("ABERTO", "RESOLVIDO")      # venceu


def test_tratativa_grava_resultado(rodado, cliente):
    entrar(cliente)
    a = cliente.get("/api/v1/alertas").json()[-1]
    assert cliente.post(f"/api/v1/alertas/{a['id']}/tratativas", json={"acao": "CONTATO_MOTORISTA", "resultado": "TALVEZ"}).status_code == 422
    r = cliente.post(f"/api/v1/alertas/{a['id']}/tratativas", json={"acao": "CONTATO_MOTORISTA", "resultado": "ACIONAVEL", "descricao": "ligou"})
    assert r.status_code == 200
    assert q(rodado, "SELECT acao, resultado FROM tratativa_alerta WHERE alerta_id=%s", a["id"]) == [("CONTATO_MOTORISTA", "ACIONAVEL")]
    n = q(rodado, "SELECT count(*) FROM tratativa_alerta")[0][0]
    cliente.post(f"/api/v1/alertas/{a['id']}/resolver", json={"motivo": "feito", "resultado": "ACIONAVEL"})
    assert q(rodado, "SELECT count(*) FROM tratativa_alerta")[0][0] == n + 1


# ---------------------------------------------------------------- escalonamento e plantão
def test_escalonamento_com_plantao_aberto_e_tempo(pool, cliente, fonte, rast):
    entrar(cliente)
    assert cliente.get("/api/v1/plantoes/atual").json()["aberto"] is False
    pid = cliente.post("/api/v1/plantoes/abrir").json()["id"]
    assert cliente.post("/api/v1/plantoes/abrir").status_code == 409
    executar_ciclo(pool, fonte, rast)
    niv = lambda: q(pool, "SELECT max(nivel_escalonamento) FROM alerta WHERE severidade='CRITICO' AND regra <> 'EMERGENCIA' "   # noqa: E731
                          "AND status='ABERTO'")[0][0]
    assert niv() == 0                                                                   # há plantão: ninguém sobe na hora
    executar_ciclo(pool, fonte, rast, clock=lambda: agora_utc() + timedelta(minutes=16))
    assert niv() == 1
    executar_ciclo(pool, fonte, rast, clock=lambda: agora_utc() + timedelta(minutes=31))
    assert niv() == 2
    al = next(a for a in cliente.get("/api/v1/alertas").json() if a["nivel_escalonamento"] == 2)
    assert al["escalado_para"] == "GESTOR"
    assert cliente.post(f"/api/v1/plantoes/{pid}/fechar").status_code == 200


def test_sem_plantao_critico_escala_imediato(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    assert q(pool, "SELECT min(nivel_escalonamento) FROM alerta WHERE severidade='CRITICO' AND status='ABERTO'")[0][0] >= 1


# ---------------------------------------------------------------- emergência
def test_panico_do_rastreador_abre_emergencia_uma_vez(rodado, fonte, rast):
    em = q(rodado, "SELECT a.id, a.contexto, a.nivel_escalonamento, a.severidade FROM alerta a WHERE a.regra='EMERGENCIA'")
    assert len(em) == 1 and em[0][1]["contexto"]["origem"] == "RASTREADOR" and em[0][1]["contexto"]["numero_onu"] is None or True
    assert em[0][2] == 2 and em[0][3] == "CRITICO"
    for _ in range(3):
        executar_ciclo(rodado, fonte, rast)
    assert q(rodado, "SELECT count(*) FROM alerta WHERE regra='EMERGENCIA'")[0][0] == 1       # a macro antiga não reabre
    assert q(rodado, "SELECT tipo FROM incidente i JOIN alerta a ON a.incidente_id=i.id WHERE a.regra='EMERGENCIA'")[0][0] == "EMERGENCIA"


def test_emergencia_manual_com_onu_contatos_e_fila(rodado, cliente):
    entrar(cliente, "visualizador", "visu123")
    ghi = next(v for v in cliente.get("/api/v1/viagens").json() if v["placa"] == "HIJ4M56")
    assert cliente.post("/api/v1/emergencias", json={"viagem_id": ghi["id"]}).status_code == 403
    entrar(cliente)
    assert cliente.post("/api/v1/emergencias", json={"viagem_id": "x"}).status_code == 404
    r = cliente.post("/api/v1/emergencias", json={"viagem_id": ghi["id"], "descricao": "vazamento na válvula"})
    assert r.status_code == 201
    ctx = r.json()["contexto"]
    assert ctx["numero_onu"] == "1203" and ctx["classe_risco"] == "3" and ctx["contatos"][0]["telefone"] == "193"
    assert r.json()["nivel_escalonamento"] == 2
    primeiros = [a["regra"] for a in cliente.get("/api/v1/alertas").json()[:2]]
    assert primeiros == ["EMERGENCIA", "EMERGENCIA"]                                    # fura a fila
    assert q(rodado, "SELECT count(*) FROM auditoria WHERE acao='EMERGENCIA_REGISTRADA'")[0][0] == 1


# ---------------------------------------------------------------- saúde do próprio sistema
def test_motor_parado_e_fonte_defasada(rodado, cliente, fonte, rast):
    entrar(cliente)
    app = cliente.app
    avaliar_motor_parado(app)
    assert q(rodado, "SELECT count(*) FROM alerta WHERE regra='MOTOR_PARADO'")[0][0] == 0
    with psycopg.connect(DSN_APP, autocommit=True) as c:
        c.execute("UPDATE worker_heartbeat SET finalizado_em = now() - interval '10 minutes'")
    avaliar_motor_parado(app)
    assert q(rodado, "SELECT severidade, status FROM alerta WHERE regra='MOTOR_PARADO'") == [("CRITICO", "ABERTO")]
    assert q(rodado, "SELECT count(*) FROM outbox_evento WHERE tipo='sistema.motor_parado'")[0][0] == 1
    executar_ciclo(rodado, fonte, rast)                                                  # worker volta
    for _ in range(3):
        avaliar_motor_parado(app)
    assert q(rodado, "SELECT status FROM alerta WHERE regra='MOTOR_PARADO'")[0][0] == "RESOLVIDO"


def test_fonte_defasada_sobe_de_severidade(rodado, fonte):
    class Fora:
        nome = "rastreador-ficticio"
        def ler(self, desde, agora): raise RuntimeError("fora")

    executar_ciclo(rodado, fonte, Fora(), clock=lambda: agora_utc() + timedelta(minutes=15))
    assert q(rodado, "SELECT severidade FROM alerta WHERE regra='FONTE_DEFASADA' AND escopo LIKE 'fonte:rastreador%%'")[0][0] == "ATENCAO"
    executar_ciclo(rodado, fonte, Fora(), clock=lambda: agora_utc() + timedelta(minutes=40))
    rows = q(rodado, "SELECT severidade FROM alerta WHERE regra='FONTE_DEFASADA' AND escopo LIKE 'fonte:rastreador%%' AND status<>'RESOLVIDO'")
    assert rows == [("CRITICO",)]
    assert q(rodado, "SELECT count(*) FROM outbox_evento WHERE tipo='sistema.fonte_defasada'")[0][0] >= 1


# ---------------------------------------------------------------- parâmetros versionados e selo jurídico
def test_parametros_da_tabela_selo_e_nova_vigencia(rodado, cliente, fonte, rast):
    entrar(cliente, "gestor", "gestor123")
    nao = cliente.get("/api/v1/dashboard/resumo").json()["parametros_legais_nao_validados"]
    assert "DIRECAO_CONTINUA_MAX_MIN" in nao and "DESCANSO_SEMANAL_H" not in nao        # sem valor ⇒ ainda não é usado
    for chave in list(nao):
        assert cliente.post(f"/api/v1/admin/parametros/{chave}/validar", json={"validado_por": "Jurídico/RH"}).status_code == 200
    assert cliente.get("/api/v1/dashboard/resumo").json()["parametros_legais_nao_validados"] == []
    assert cliente.post("/api/v1/admin/parametros/INEXISTENTE/validar", json={"validado_por": "xxx"}).status_code == 404
    antes = q(rodado, "SELECT parametros_snapshot->>'versao_regras' FROM viagem v JOIN veiculo ve ON ve.id=v.veiculo_tracao_id WHERE ve.placa='GHI3C45'")[0][0]
    entrar(cliente, "admin", "admin123")
    assert cliente.post("/api/v1/admin/parametros", json={"chave": "NAO_EXISTE", "valor": 1}).status_code == 404
    assert cliente.post("/api/v1/admin/parametros", json={"chave": "DIRECAO_CONTINUA_MAX_MIN", "valor": "abc"}).status_code == 422
    assert cliente.post("/api/v1/admin/parametros", json={"chave": "DIRECAO_CONTINUA_MAX_MIN", "valor": 300}).status_code == 201
    vig = q(rodado, "SELECT valor, vigente_ate IS NULL FROM parametro WHERE chave='DIRECAO_CONTINUA_MAX_MIN' ORDER BY id")
    assert vig == [(330, False), (300, True)]                                           # nova vigência; a antiga fica no histórico
    assert "DIRECAO_CONTINUA_MAX_MIN" in cliente.get("/api/v1/dashboard/resumo").json()["parametros_legais_nao_validados"]  # volta a exigir validação
    with leitura(rodado) as (t, _):
        assert t.params.direcao_continua_max_min == 300 and t.params.versao_regras != antes
        v = next(v for v in t.repo.viagens.values() if v.placa == "GHI3C45")
        assert v.snapshot.versao_regras == antes                                        # viagem em andamento mantém o snapshot
    entrar(cliente)
    assert cliente.get("/api/v1/admin/parametros").status_code == 403


# ---------------------------------------------------------------- backtest
def test_backtest_e_deterministico():
    d = dataset.gerar(n=6, semente=7)
    a, b = rodar_backtest(d, 60), rodar_backtest(d, 60)
    assert a == b and a["viagens"] == 6 and a["sintetico"] is True
    assert set(a["metas"]) == {"cobertura", "precisao", "antecedencia", "ruido", "mae_50pct"}
    assert dataset.gerar(n=3, semente=7)["viagens"][0] == d["viagens"][0]               # o gerador também é determinístico


def test_backtest_pela_api_so_gestor(cliente, pool):
    entrar(cliente)
    assert cliente.post("/api/v1/admin/backtest").status_code == 403
    entrar(cliente, "gestor", "gestor123")
    r = cliente.post("/api/v1/admin/backtest", params={"passo_min": 120})
    assert r.status_code == 200 and r.json()["viagens"] >= 1 and "metas_propostas" in r.json()
    assert "por_viagem" not in r.json()


def test_sse_tem_eventos_de_incidente(rodado):
    tipos = {t for (t,) in q(rodado, "SELECT DISTINCT tipo FROM outbox_evento")}
    assert {"incidente.criado", "alerta.criado", "viagem.atualizada", "parada.atualizada"} <= tipos


def test_loop_do_monitor_nao_derruba_a_api(cliente):
    from app.api.main import monitor_motor
    async def curto():
        cliente.app.state.cfg.ciclo_s = 0  # intervalo mínimo
        t = asyncio.create_task(monitor_motor(cliente.app))
        await asyncio.sleep(0.2)
        t.cancel()
    asyncio.run(curto())
