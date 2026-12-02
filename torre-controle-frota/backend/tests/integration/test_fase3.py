from datetime import timedelta

import psycopg
import pytest

from app.adapters.sources.rastreador_ficticio import RastreadorFicticio
from app.adapters.sources.ttl_ficticio import TtlFicticio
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


def q(pool, sql, *a):
    with pool.connection() as c:
        return c.execute(sql, a).fetchall()


def viagem_de(pool, placa):
    return q(pool, "SELECT v.id, v.fase::text, v.movimento::text, v.saida_origem_em, v.chegada_destino_geocerca_em FROM viagem v "
                   "JOIN veiculo ve ON ve.id = v.veiculo_tracao_id WHERE ve.placa=%s AND v.fase <> 'CANCELADA'", placa)[0]


# ---------------------------------------------------------------- fases e movimento por GPS
def test_fases_por_gps(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    assert viagem_de(pool, "ABC1A23")[1] == "NO_DESTINO" and viagem_de(pool, "ABC1A23")[4] is not None
    assert viagem_de(pool, "JKL4D56")[1] == "EM_TRANSITO" and viagem_de(pool, "JKL4D56")[3] is not None
    assert viagem_de(pool, "GHI3C45")[2] == "EM_MOVIMENTO"
    assert viagem_de(pool, "ABC1A23")[2] == "PARADO"
    assert viagem_de(pool, "PQR6F78")[2] == "SEM_SINAL"
    v = viagem_de(pool, "VWX8H90")
    assert v[1] == "DOCUMENTADA" and v[3] is None                              # contingência que ainda não saiu


def test_multi_entrega_e_composicao(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    vid = viagem_de(pool, "EFG1K23")[0]
    ent = q(pool, "SELECT sequencia, status, cliente FROM entrega WHERE viagem_id=%s ORDER BY sequencia", vid)
    assert [(e[0], e[1]) for e in ent] == [(1, "CONCLUIDA"), (2, "NO_LOCAL")]     # só a última leva ao destino
    comp = q(pool, "SELECT vc.posicao, ve.placa, ve.papel FROM viagem_composicao vc JOIN veiculo ve ON ve.id=vc.veiculo_id "
                   "WHERE vc.viagem_id=%s ORDER BY 1", vid)
    assert comp == [(0, "EFG1K23", "TRACAO"), (1, "RBQ1A11", "REBOQUE"), (2, "RBQ2B22", "REBOQUE")]
    assert viagem_de(pool, "EFG1K23")[1] == "NO_DESTINO"


def test_paradas_classificadas_automaticamente(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    vid = viagem_de(pool, "ABC1A23")[0]
    r = {m: (c, por) for m, c, por in q(pool, "SELECT coalesce(motivo,'-'), categoria, classificado_por FROM parada WHERE viagem_id=%s", vid)}
    assert r["REFEICAO"] == ("ORCADA", "SISTEMA")                              # posto cadastrado
    assert r["FISCALIZACAO"] == ("EXTRAORDINARIA_JUSTIFICADA", "MACRO")        # macro do rastreador
    assert r["DESCANSO_INTERJORNADA"][0] == "ORCADA"                            # dentro do orçamento da rota
    assert r["ESPERA_ORIGEM"][0] == "PENDENTE" and r["DESCARGA"][0] == "ORCADA"
    # a fiscalização (macro) move o prazo ajustado em ~2 h (RF-08)
    contratual, ajustado = q(pool, "SELECT prazo_contratual_em, prazo_ajustado_em FROM viagem WHERE id=%s", vid)[0]
    assert timedelta(hours=1.5) < ajustado - contratual < timedelta(hours=2.5)


def test_ruido_gps_nao_cria_parada_extra(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)                                            # DEF2B34 tem um ponto ruim a ~3 km durante o descanso
    vid = viagem_de(pool, "DEF2B34")[0]
    motivos = [m for (m,) in q(pool, "SELECT coalesce(motivo,'-') FROM parada WHERE viagem_id=%s", vid)]
    assert motivos.count("DESCANSO_INTERJORNADA") == 1


def test_ciclos_seguintes_sao_idempotentes(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    n_par = q(pool, "SELECT count(*) FROM parada")[0][0]
    n_pos = q(pool, "SELECT count(*) FROM posicao")[0][0]
    ev = q(pool, "SELECT count(*) FROM outbox_evento WHERE tipo = 'parada.atualizada'")[0][0]
    executar_ciclo(pool, fonte, rast)
    assert q(pool, "SELECT count(*) FROM parada")[0][0] == n_par                 # mesmos ids: nada duplicado
    assert q(pool, "SELECT count(*) FROM posicao")[0][0] >= n_pos                # só pode ter chegado posição nova
    assert q(pool, "SELECT count(*) FROM outbox_evento WHERE tipo = 'parada.atualizada'")[0][0] <= ev + 2   # paradas abertas crescem


def test_particoes_criadas_para_cada_mes_das_posicoes(pool, fonte, rast, banco):
    executar_ciclo(pool, fonte, rast)
    meses = {m for (m,) in q(pool, "SELECT to_char(registrado_em, 'YYYY_MM') FROM posicao GROUP BY 1")}
    with psycopg.connect(banco) as c:
        part = {r[0] for r in c.execute("SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid "
                                        "WHERE i.inhparent='posicao'::regclass")}
    assert meses and all(f"posicao_{m}" in part for m in meses)


# ---------------------------------------------------------------- alertas
def test_alertas_de_gps(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    ab = {(r, e.split(":")[0]) for r, e in q(pool, "SELECT regra, escopo FROM alerta WHERE status <> 'RESOLVIDO'")}
    regras = {r for r, _ in ab}
    assert {"SEM_SAIDA_APOS_DOC", "SEM_SINAL", "PARADA_PENDENTE", "PERMANENCIA_DESTINO", "ATRASO_PROVAVEL"} <= regras
    sev = q(pool, "SELECT severidade FROM alerta WHERE regra='PARADA_PENDENTE'")[0][0]
    assert sev in ("ATENCAO", "CRITICO")


def test_sem_sinal_sobe_de_severidade_no_mesmo_alerta(pool, fonte, rast):
    executar_ciclo(pool, fonte, rast)
    n = q(pool, "SELECT count(*) FROM alerta WHERE regra='SEM_SINAL'")[0][0]
    assert n == 1
    executar_ciclo(pool, fonte, rast, clock=lambda: agora_utc() + timedelta(hours=2))   # 2 h depois: > 90 min sem sinal
    rows = q(pool, "SELECT severidade, status FROM alerta WHERE regra='SEM_SINAL' AND status <> 'RESOLVIDO'")
    assert len(rows) == 1 and rows[0][0] == "CRITICO"                                    # subiu no MESMO registro


# ---------------------------------------------------------------- posição antiga que chega tarde
@pytest.mark.parametrize("de_h,ate_h,motivo,min_h", [
    (26, 34, "DESCANSO_INTERJORNADA", 10.5),   # lacuna no fim da parada mais recente fechada
    (12.9, 13.7, "REFEICAO", 0.9),             # lacuna numa parada ANTIGA (a âncora já passou dela): recua e reprocessa
])
def test_posicao_antiga_reprocessa_a_parada(pool, fonte, rast, base, de_h, ate_h, motivo, min_h):
    class Atrasado:
        """Retém as posições de ABC1A23 numa janela e as entrega depois (buffer do rastreador), com hora ANTIGA."""
        nome = rast.nome

        def __init__(self):
            self.liberar = False
            t0 = base - timedelta(hours=70)
            self.ini, self.fim = t0 + timedelta(hours=de_h), t0 + timedelta(hours=ate_h)

        def ler(self, desde, agora):
            tudo = rast.ler(desde.replace(year=2000), agora)       # o buffer guarda tudo; o que sai depende de `liberar`
            seg = [b for b in tudo if b.placa == "ABC1A23" and self.ini <= b.registrado_em <= self.fim]
            if not self.liberar:
                return [b for b in tudo if b not in seg and b.recebido_em > desde]
            return [b.__class__(**{**b.__dict__, "recebido_em": agora}) for b in seg]   # chegam AGORA, com hora antiga

    ar = Atrasado()
    executar_ciclo(pool, fonte, ar)
    executar_ciclo(pool, fonte, ar)                                  # a âncora avança além da lacuna
    vid = viagem_de(pool, "ABC1A23")[0]
    horas = lambda: sorted(round((f - i).total_seconds() / 3600, 2) for i, f in q(  # noqa: E731
        pool, "SELECT inicio_em, fim_em FROM parada WHERE viagem_id=%s AND coalesce(motivo,'-') = %s", vid, motivo)
        if f is not None)
    antes = horas()
    n_antes = q(pool, "SELECT count(*) FROM parada WHERE viagem_id=%s", vid)[0][0]
    assert not antes or max(antes) < min_h                          # com a lacuna a parada está quebrada ou encurtada
    ar.liberar = True
    executar_ciclo(pool, fonte, ar)
    depois = horas()
    assert depois and max(depois) >= min_h                          # reprocessada: a parada voltou inteira
    assert q(pool, "SELECT count(*) FROM parada WHERE viagem_id=%s AND motivo = %s", vid, motivo)[0][0] == 1
    assert q(pool, "SELECT count(*) FROM parada WHERE viagem_id=%s", vid)[0][0] <= n_antes + 1


def test_rastreador_fora_do_ar_nao_derruba(pool, fonte, rast, cliente):
    executar_ciclo(pool, fonte, rast)

    class Fora:
        nome = rast.nome
        def ler(self, desde, agora): raise RuntimeError("rastreador fora do ar")

    executar_ciclo(pool, fonte, Fora())
    entrar(cliente)
    h = cliente.get("/api/v1/health").json()
    assert h["status"] == "degradado" and "rastreador fora do ar" in h["rastreador"]["erro"] and h["motor_ok"] is True
    assert len(cliente.get("/api/v1/viagens").json()) >= 7                              # painel segue com o que tem


# ---------------------------------------------------------------- API: cascata, timeline, mapa, classificação, baixa
def test_api_cascata_soma_e_cobertura(pool, fonte, rast, cliente):
    executar_ciclo(pool, fonte, rast)
    entrar(cliente)
    for v in cliente.get("/api/v1/viagens").json():
        c = cliente.get(f"/api/v1/viagens/{v['id']}/cascata").json()
        assert c["soma_h"] == pytest.approx(c["total_h"], abs=0.05), v["placa"]       # RF-19
    abc = next(v for v in cliente.get("/api/v1/viagens").json() if v["placa"] == "ABC1A23")
    c = cliente.get(f"/api/v1/viagens/{abc['id']}/cascata").json()
    assert c["segmentos"]["PATIO_ORIGEM"] > 8 and c["segmentos"]["DESCARGA"] > 30 and c["extraordinarias"]["FISCALIZACAO"] > 1.5
    assert c["cobertura_pct"] == 100.0


def test_api_timeline_posicoes_e_mapa(pool, fonte, rast, cliente):
    executar_ciclo(pool, fonte, rast)
    entrar(cliente)
    abc = next(v for v in cliente.get("/api/v1/viagens").json() if v["placa"] == "ABC1A23")
    tl = cliente.get(f"/api/v1/viagens/{abc['id']}/timeline").json()
    eixos = {x["eixo"] for x in tl}
    assert {"ABERTURA", "SAIDA", "CHEGADA", "PARADA_INICIO", "PARADA_FIM"} <= eixos and tl == sorted(tl, key=lambda x: x["em"])
    p = cliente.get(f"/api/v1/viagens/{abc['id']}/posicoes").json()
    assert p["total"] > 500 and len(p["pontos"]) <= 2100 and len(p["pontos"][0]) == 4
    m = cliente.get("/api/v1/mapa/base").json()
    assert len(m["locais"]) == 6 and len(m["corredor"]) == 11 and m["pmtiles"] is False
    assert cliente.get("/tiles/bahia.pmtiles").status_code == 404
    det = cliente.get(f"/api/v1/viagens/{abc['id']}").json()
    assert det["km_percorridos"] > 800 and len(det["paradas"]) == 5 and det["movimento"] == "PARADO"


def test_classificacao_manual_move_o_prazo_e_resolve_alerta(pool, fonte, rast, cliente):
    executar_ciclo(pool, fonte, rast)
    entrar(cliente, "visualizador", "visu123")
    ghi = next(v for v in cliente.get("/api/v1/viagens").json() if v["placa"] == "GHI3C45")
    pend = q(pool, "SELECT id::text FROM parada WHERE viagem_id=%s AND categoria='PENDENTE' AND motivo IS NULL", ghi["id"])
    assert len(pend) == 1
    pid = pend[0][0]
    corpo = {"categoria": "EXTRAORDINARIA_JUSTIFICADA", "motivo": "FISCALIZACAO", "observacao": "blitz da PRF"}
    assert cliente.post(f"/api/v1/paradas/{pid}/classificar", json=corpo).status_code == 403
    entrar(cliente)
    assert cliente.post(f"/api/v1/paradas/{pid}/classificar", json={"categoria": "ORCADA", "motivo": "FISCALIZACAO"}).status_code == 422
    r = cliente.post(f"/api/v1/paradas/{pid}/classificar", json=corpo)
    assert r.status_code == 200
    contratual, ajustado = q(pool, "SELECT prazo_contratual_em, prazo_ajustado_em FROM viagem WHERE id=%s", ghi["id"])[0]
    assert ajustado - contratual > timedelta(hours=1.4)                                  # parada de 1,6 h justificada
    assert q(pool, "SELECT classificado_por, observacao FROM parada WHERE id=%s", pid)[0] == ("PLANTONISTA", "blitz da PRF")
    assert q(pool, "SELECT count(*) FROM auditoria WHERE acao='PARADA_CLASSIFICADA'")[0][0] == 1
    for _ in range(3):                                                                    # a manual sobrevive aos ciclos
        executar_ciclo(pool, fonte, rast)
    assert q(pool, "SELECT categoria, classificado_por FROM parada WHERE id=%s", pid)[0] == ("EXTRAORDINARIA_JUSTIFICADA", "PLANTONISTA")
    assert q(pool, "SELECT count(*) FROM alerta WHERE regra='PARADA_PENDENTE' AND viagem_id=%s AND status <> 'RESOLVIDO'", ghi["id"])[0][0] == 0
    assert q(pool, "SELECT count(*) FROM parada WHERE viagem_id=%s", ghi["id"])[0][0] == 2    # sem duplicar paradas


def test_qualidade_da_baixa_por_cliente_e_usuario(pool, fonte, rast, cliente):
    executar_ciclo(pool, fonte, rast)
    entrar(cliente)
    abc = next(v for v in cliente.get("/api/v1/viagens").json() if v["placa"] == "ABC1A23")
    assert cliente.get("/api/v1/kpis/qualidade-baixa").json() == []
    r = cliente.patch(f"/api/v1/viagens/{abc['id']}/fase", json={"fase": "ENTREGUE", "motivo": "descarga concluída"},
                      headers={"If-Match": f'"{abc["version"]}"'})
    assert r.status_code == 200
    por_cliente = cliente.get("/api/v1/kpis/qualidade-baixa", params={"agrupar": "cliente"}).json()
    por_usuario = cliente.get("/api/v1/kpis/qualidade-baixa", params={"agrupar": "usuario"}).json()
    assert por_cliente[0]["grupo"] == "Cliente Demo" and por_cliente[0]["viagens"] == 1 and por_cliente[0]["media_h"] > 1
    assert por_usuario[0]["grupo"] == "plantonista"
    assert cliente.get("/api/v1/kpis/qualidade-baixa", params={"agrupar": "x"}).status_code == 422
    cas = cliente.get("/api/v1/kpis/cascata").json()
    assert cas["viagens"] >= 6 and cas["media_h"]["PATIO_ORIGEM"] > 0


def test_ciclo_com_gps_cabe_no_orcamento(pool, fonte, rast):
    import time
    executar_ciclo(pool, fonte, rast)
    t = time.time()
    executar_ciclo(pool, fonte, rast)
    assert time.time() - t < 10                                                          # RNF: ciclo < 10 s
    with leitura(pool) as (torre, _):
        assert sum(len(v) for v in torre.repo.posicoes.values()) > 0


def test_banco_so_com_papel_da_aplicacao_nao_apaga_posicao_de_outro_mes(pool):
    with psycopg.connect(DSN_APP) as c:
        c.execute("SELECT 1")  # papel torre_app conecta; manutenção de partição só via função SECURITY DEFINER
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("DROP TABLE posicao")
