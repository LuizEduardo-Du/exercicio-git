import asyncio
from datetime import timedelta

import psycopg
import pytest

from app.adapters.sources.ttl_ficticio import TtlFicticio
from app.api.sse import Notificador, gerar_eventos
from app.services.uow import agora_utc, escrita, leitura
from app.worker.main import Lider, executar_ciclo, manutencao
from tests.conftest import DSN_APP
from tests.integration.conftest import entrar


def conta(pool, sql, *a):
    with pool.connection() as c:
        return c.execute(sql, a).fetchone()[0]


@pytest.fixture
def fonte():
    return TtlFicticio(agora_utc())


# ---------------------------------------------------------------- banco e persistência
def test_postgis_e_migracoes(banco):
    with psycopg.connect(banco) as c:
        assert c.execute("SELECT PostGIS_Version()").fetchone()[0].startswith("3")
        assert c.execute("SELECT count(*) FROM schema_migracao").fetchone()[0] == 3


def test_ciclo_persiste_viagens_conflitos_alertas(pool, fonte):
    executar_ciclo(pool, fonte)
    assert conta(pool, "SELECT count(*) FROM viagem") == 10
    assert conta(pool, "SELECT count(*) FROM conflito WHERE status='ABERTO'") == 4
    assert conta(pool, "SELECT count(*) FROM alerta WHERE regra='PRAZO_ESTOURADO'") == 1
    assert conta(pool, "SELECT count(*) FROM documento_viagem") == 16      # os 2 CT-e futuros da demo ainda não existem na fonte
    assert conta(pool, "SELECT (parametros_snapshot->>'sla_horas')::numeric FROM viagem LIMIT 1") == 48
    assert conta(pool, "SELECT count(*) FROM documento_viagem WHERE viagem_id IS NULL AND situacao='AUTORIZADO'") >= 4


def test_segundo_ciclo_e_idempotente_e_nao_inunda_outbox(pool, fonte):
    executar_ciclo(pool, fonte)
    antes = conta(pool, "SELECT count(*) FROM outbox_evento")
    n_v, n_a = conta(pool, "SELECT count(*) FROM viagem"), conta(pool, "SELECT count(*) FROM alerta")
    executar_ciclo(pool, fonte)
    assert conta(pool, "SELECT count(*) FROM viagem") == n_v and conta(pool, "SELECT count(*) FROM alerta") == n_a
    assert conta(pool, "SELECT count(*) FROM outbox_evento") == antes


def test_recarga_reproduz_o_estado(pool, fonte):
    executar_ciclo(pool, fonte)
    with leitura(pool) as (t, _):
        vs = {v.numero: v for v in t.repo.viagens.values()}
    assert len(vs) == 10 and vs[1].calculo.situacao.value == "ATRASADA"
    assert all(v.cte_chaves for v in vs.values())
    assert vs[1].snapshot.sla_horas == 48 and len(vs[1].eventos) >= 1


def test_outbox_tipos_e_atomicidade(pool, fonte):
    executar_ciclo(pool, fonte)
    tipos = {r[0] for r in psycopg.connect(DSN_APP).execute("SELECT DISTINCT tipo FROM outbox_evento")}
    assert {"viagem.atualizada", "alerta.criado", "conflito.criado"} <= tipos
    antes = conta(pool, "SELECT count(*) FROM outbox_evento")
    with pytest.raises(RuntimeError):
        with escrita(pool, fonte) as (t, _):
            t.params.ciclos_confirmacao = 3
            t.ciclo_manual = True
            t.ingerir()
            raise RuntimeError("falha no meio da transação")
    assert conta(pool, "SELECT count(*) FROM outbox_evento") == antes  # rollback leva tudo junto


def test_acao_humana_reflete_no_banco(pool, fonte):
    executar_ciclo(pool, fonte)
    with escrita(pool, None) as (t, p):
        v = next(v for v in t.repo.viagens.values() if v.numero == 4)
        t.mudar_fase_manual(v.id, __import__("app.domain.modelos", fromlist=["Fase"]).Fase.ENTREGUE, "baixa", "plantonista", v.version)
    assert conta(pool, "SELECT fase::text FROM viagem WHERE numero=4") == "ENTREGUE"
    assert conta(pool, "SELECT chegada_fonte FROM viagem WHERE numero=4") == "BAIXA_MANUAL"
    assert conta(pool, "SELECT count(*) FROM evento_viagem e JOIN viagem v ON v.id=e.viagem_id WHERE e.tipo='FASE' AND v.numero=4") == 1


# ---------------------------------------------------------------- worker: líder, heartbeat, falhas
def test_trava_de_lider_um_so_worker():
    a, b = Lider(DSN_APP), Lider(DSN_APP)
    try:
        assert a.tentar() is True
        assert b.tentar() is False          # outro processo não executa jobs em duplicidade
        a.soltar()
        assert b.tentar() is True
    finally:
        a.soltar(); b.soltar()


def test_heartbeat_e_motor_parado(pool, fonte, cliente):
    entrar(cliente)
    assert cliente.get("/api/v1/health").json()["motor_ok"] is False        # nunca rodou
    assert cliente.get("/api/v1/dashboard/resumo").json()["motor"]["parado"] is True
    executar_ciclo(pool, fonte)
    assert cliente.get("/api/v1/health").json()["motor_ok"] is True
    with psycopg.connect(DSN_APP, autocommit=True) as c:                      # "mata" o worker: heartbeat envelhece
        c.execute("UPDATE worker_heartbeat SET finalizado_em = now() - interval '10 minutes'")
    assert cliente.get("/api/v1/health").json()["motor_ok"] is False
    assert cliente.get("/api/v1/dashboard/resumo").json()["motor"]["parado"] is True


def test_fonte_fora_do_ar_degrada_sem_cair(pool, fonte, cliente):
    executar_ciclo(pool, fonte)

    class Quebrada:
        nome = "ttl-ficticio"
        def ler(self, agora): raise RuntimeError("TTL fora do ar")

    executar_ciclo(pool, Quebrada())
    h = cliente.get("/api/v1/health").json()
    assert h["status"] == "degradado" and "TTL fora do ar" in h["fonte"]["erro"] and h["motor_ok"] is True
    assert conta(pool, "SELECT count(*) FROM viagem") == 10                    # dados preservados
    executar_ciclo(pool, fonte)
    assert cliente.get("/api/v1/health").json()["status"] == "ok"


# ---------------------------------------------------------------- partições e manutenção
def test_particoes_de_posicao(pool, banco):
    with psycopg.connect(banco, autocommit=True) as c:
        c.execute("SELECT criar_particao_posicao('2020-01-15')")
        c.execute("SELECT criar_particao_posicao(current_date)")
    with pool.connection() as c:  # papel da aplicação chama as funções SECURITY DEFINER
        feitas = c.execute("SELECT manter_particoes_posicao(180)").fetchone()[0]
    assert "posicao_2020_01" in feitas
    with psycopg.connect(banco) as c:
        nomes = {r[0] for r in c.execute("SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid "
                                         "WHERE i.inhparent='posicao'::regclass")}
        assert len(nomes) >= 2 and "posicao_2020_01" not in nomes
        c.execute("INSERT INTO posicao (veiculo_id, registrado_em, geom, fonte) VALUES (gen_random_uuid(), now(), "
                  "ST_GeogFromText('POINT(-38.5 -12.9)'), 'teste')")
        assert c.execute("SELECT count(*) FROM posicao").fetchone()[0] == 1


def test_manutencao_roda_e_verifica_auditoria(pool, fonte):
    executar_ciclo(pool, fonte)
    from app.config import Settings
    r = manutencao(pool, Settings())
    assert r["auditoria_ok"] is True


# ---------------------------------------------------------------- auditoria encadeada
def test_auditoria_encadeada_detecta_adulteracao(pool, fonte, cliente, banco):
    executar_ciclo(pool, fonte)
    entrar(cliente, "plantonista")
    a = cliente.get("/api/v1/alertas").json()[0]
    assert cliente.post(f"/api/v1/alertas/{a['id']}/reconhecer").status_code == 200
    entrar(cliente, "gestor", "gestor123")
    v = cliente.get("/api/v1/admin/auditoria/verificar").json()
    assert v["cadeia_integra"] is True and v["registros"] >= 3
    with psycopg.connect(DSN_APP) as c:                                         # app não pode alterar nem apagar
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("UPDATE auditoria SET acao='X'")
    with psycopg.connect(DSN_APP) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("DELETE FROM auditoria")
    with psycopg.connect(banco, autocommit=True) as c:                          # dono do banco adultera
        c.execute("UPDATE auditoria SET acao = 'ALERTA_ADULTERADO' WHERE acao = 'ALERTA_ACK'")
    v = cliente.get("/api/v1/admin/auditoria/verificar").json()
    assert v["cadeia_integra"] is False and v["primeiro_id_quebrado"] is not None


# ---------------------------------------------------------------- RBAC, CSRF, sessão, bloqueio
def test_exige_login_e_credencial_invalida(cliente):
    r = cliente.get("/api/v1/viagens")
    assert r.status_code == 401 and r.headers["content-type"].startswith("application/problem+json")
    assert cliente.post("/api/v1/auth/login", json={"login": "plantonista", "senha": "x"}).status_code == 401


def test_rbac_por_perfil(pool, fonte, cliente):
    executar_ciclo(pool, fonte)
    entrar(cliente, "visualizador", "visu123")
    assert cliente.get("/api/v1/viagens").status_code == 200
    a = cliente.get("/api/v1/alertas").json()[0]
    assert cliente.post(f"/api/v1/alertas/{a['id']}/reconhecer").status_code == 403
    assert cliente.get("/api/v1/admin/usuarios").status_code == 403
    entrar(cliente, "plantonista")
    assert cliente.post(f"/api/v1/alertas/{a['id']}/reconhecer").json()["status"] == "RECONHECIDO"
    assert cliente.get("/api/v1/admin/auditoria/verificar").status_code == 403
    assert cliente.get("/api/v1/admin/usuarios").status_code == 403
    entrar(cliente, "admin", "admin123")
    assert len(cliente.get("/api/v1/admin/usuarios").json()) == 6


def test_cancelar_viagem_exige_supervisor(pool, fonte, cliente):
    executar_ciclo(pool, fonte)
    with escrita(pool, None) as (t, _):  # cria o conflito CANCELAMENTO_COM_MOVIMENTO
        from app.domain.modelos import Fase
        v = next(v for v in t.repo.viagens.values() if "CTE-0010" in v.cte_chaves)
        t.mudar_fase_manual(v.id, Fase.EM_TRANSITO, "saiu", "plantonista", None)
    # avança o relógio 10 min: o cancelamento do CT-e (base+5 min) passa a valer com a viagem já em trânsito
    executar_ciclo(pool, fonte, clock=lambda: agora_utc() + timedelta(minutes=10))
    entrar(cliente, "plantonista")
    cf = next((c for c in cliente.get("/api/v1/conflitos", params={"status": "ABERTO"}).json()
               if c["tipo"] == "CANCELAMENTO_COM_MOVIMENTO"), None)
    assert cf is not None
    body = {"acao": "CANCELAR_VIAGEM", "motivo": "cliente cancelou"}
    assert cliente.post(f"/api/v1/conflitos/{cf['id']}/resolver", json=body).status_code == 403
    entrar(cliente, "supervisor", "super123")
    assert cliente.post(f"/api/v1/conflitos/{cf['id']}/resolver", json=body).status_code == 200
    assert conta(pool, "SELECT fase::text FROM viagem WHERE id = (SELECT viagem_id FROM documento_viagem WHERE chave_acesso='CTE-0010')") == "CANCELADA"


def test_csrf_obrigatorio_em_escrita(pool, fonte, cliente):
    executar_ciclo(pool, fonte)
    entrar(cliente)
    a = cliente.get("/api/v1/alertas").json()[0]
    tok = cliente.headers.pop("X-CSRF-Token")
    assert cliente.post(f"/api/v1/alertas/{a['id']}/reconhecer").status_code == 403
    assert cliente.post(f"/api/v1/alertas/{a['id']}/reconhecer", headers={"X-CSRF-Token": "errado"}).status_code == 403
    assert cliente.post(f"/api/v1/alertas/{a['id']}/reconhecer", headers={"X-CSRF-Token": tok}).status_code == 200


def test_dispositivo_tv_somente_leitura_e_restrito_por_rede(pool, fonte, cfg):
    from fastapi.testclient import TestClient

    from app.api.main import create_app
    executar_ciclo(pool, fonte)
    with TestClient(create_app(cfg, pool), client=("8.8.8.8", 1)) as fora:      # fora da rede permitida
        assert fora.post("/api/v1/auth/login", json={"login": "tv", "senha": "tv-sala-123"}).status_code == 403
    with TestClient(create_app(cfg, pool), client=("127.0.0.1", 1)) as dentro:
        r = entrar(dentro, "tv", "tv-sala-123")
        assert r["tipo"] == "DISPOSITIVO" and dentro.get("/api/v1/viagens").status_code == 200
        a = dentro.get("/api/v1/alertas").json()[0]
        assert dentro.post(f"/api/v1/alertas/{a['id']}/reconhecer").status_code == 403
        assert dentro.get("/api/v1/auth/me").json()["pode_escrever"] is False


def test_bloqueio_por_tentativas(cliente):
    for _ in range(5):
        assert cliente.post("/api/v1/auth/login", json={"login": "supervisor", "senha": "errada"}).status_code == 401
    assert cliente.post("/api/v1/auth/login", json={"login": "supervisor", "senha": "super123"}).status_code == 423


def test_sessao_sobrevive_a_reinicio_da_api(pool, cfg):
    from fastapi.testclient import TestClient

    from app.api.main import create_app
    with TestClient(create_app(cfg, pool), client=("127.0.0.1", 1)) as c1:
        entrar(c1)
        cookies = dict(c1.cookies)
    with TestClient(create_app(cfg, pool), client=("127.0.0.1", 1), cookies=cookies) as c2:
        assert c2.get("/api/v1/auth/me").json()["login"] == "plantonista"


def test_baixa_com_etag_e_versao(pool, fonte, cliente):
    executar_ciclo(pool, fonte)
    entrar(cliente)
    v = cliente.get("/api/v1/viagens").json()[0]
    j = {"fase": "ENTREGUE", "motivo": "baixa"}
    assert cliente.patch(f"/api/v1/viagens/{v['id']}/fase", json=j, headers={"If-Match": '"999"'}).status_code == 412
    r = cliente.patch(f"/api/v1/viagens/{v['id']}/fase", json=j, headers={"If-Match": f'"{v["version"]}"'})
    assert r.status_code == 200 and r.json()["fase"] == "ENTREGUE"
    assert cliente.patch(f"/api/v1/viagens/{v['id']}/fase", json={"fase": "EM_TRANSITO", "motivo": "x"}).status_code == 422


def test_admin_cria_usuario_e_desativa(cliente):
    entrar(cliente, "admin", "admin123")
    r = cliente.post("/api/v1/admin/usuarios", json={"nome": "Novo", "login": "novo1", "senha": "senhaforte1", "perfil": "PLANTONISTA"})
    assert r.status_code == 201
    uid = r.json()["id"]
    assert cliente.post("/api/v1/admin/usuarios", json={"nome": "x", "login": "novo1", "senha": "senhaforte1", "perfil": "PLANTONISTA"}).status_code == 409
    assert cliente.post("/api/v1/admin/usuarios", json={"nome": "d", "login": "disp1", "senha": "senhaforte1", "perfil": "VISUALIZADOR", "tipo": "DISPOSITIVO"}).status_code == 422
    assert cliente.patch(f"/api/v1/admin/usuarios/{uid}", json={"ativo": False}).status_code == 200
    cliente.headers.pop("X-CSRF-Token"); cliente.cookies.clear()
    assert cliente.post("/api/v1/auth/login", json={"login": "novo1", "senha": "senhaforte1"}).status_code == 401


# ---------------------------------------------------------------- SSE
def _coletar(pool, ultimo, n, notif=None, keep=0.2):
    async def run():
        notif_ = notif or Notificador(DSN_APP)
        saida = []
        async def desc(): return len(saida) >= n
        async for chunk in gerar_eventos(pool, notif_, ultimo, desc, keepalive_s=keep):
            if chunk.startswith("id:"):
                saida.append(chunk)
        return saida
    return asyncio.run(asyncio.wait_for(run(), 10))


def test_sse_replay_por_last_event_id(pool, fonte):
    executar_ciclo(pool, fonte)
    todos = _coletar(pool, 0, 5)
    ids = [int(x.split("\n")[0][4:]) for x in todos]
    assert ids == sorted(ids) and "event: " in todos[0] and "data: " in todos[0]
    corte = ids[1]
    resto = _coletar(pool, corte, 3)
    assert all(int(x.split("\n")[0][4:]) > corte for x in resto)          # reconectou sem repetir nem perder
    assert int(resto[0].split("\n")[0][4:]) == corte + 1


def test_sse_entrega_evento_novo_ao_vivo(pool, fonte):
    executar_ciclo(pool, fonte)

    async def run():
        n = Notificador(DSN_APP)
        tarefa = asyncio.create_task(n.rodar())
        await asyncio.sleep(0.3)
        recebidos = []
        async def desc(): return bool(recebidos)
        async def produtor():
            await asyncio.sleep(0.5)
            with pool.connection() as c:
                c.execute("INSERT INTO outbox_evento (tipo, payload) VALUES ('sistema.teste', '{\"x\":1}')")
        prod = asyncio.create_task(produtor())
        async for chunk in gerar_eventos(pool, n, None, desc, keepalive_s=5):
            if "sistema.teste" in chunk:
                recebidos.append(chunk)
        await prod
        tarefa.cancel()
        return recebidos
    assert asyncio.run(asyncio.wait_for(run(), 10))
