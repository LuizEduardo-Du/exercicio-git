"""Integração com o sistema hospedeiro (Central de Controle): prefixo /torre e login único por cabeçalho."""
import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.config import Settings
from tests.conftest import DSN_ADMIN, DSN_APP


def cfg(**kw):
    return Settings(db_dsn=DSN_APP, db_dsn_admin=DSN_ADMIN, ciclo_s=60, **kw)


H = {"X-Remote-User": "Maria.Souza", "X-Remote-Nome": "Maria Souza", "X-Remote-Perfil": "Plantonista"}


def test_prefixo_e_injetado_no_painel(pool):
    with TestClient(create_app(cfg(base_path="/torre"), pool, monitor=False)) as c:
        html = c.get("/").text
        assert 'href="/torre/static/vendor/maplibre-gl.css"' in html and "__BASE__" not in html
        assert c.get("/static/vendor/maplibre-gl.js").status_code == 200
    with TestClient(create_app(cfg(), pool, monitor=False)) as c:
        assert 'href="/static/vendor/maplibre-gl.css"' in c.get("/").text


def test_sso_por_cabecalho_cria_usuario_e_sessao(pool):
    with TestClient(create_app(cfg(auth_modo="cabecalho", base_path="/torre"), pool, monitor=False), client=("127.0.0.1", 1)) as c:
        assert "Path=/torre" in c.get("/api/v1/auth/me", headers=H).headers["set-cookie"]   # o cookie só vale sob /torre
    with TestClient(create_app(cfg(auth_modo="cabecalho"), pool, monitor=False), client=("127.0.0.1", 1)) as c:
        r = c.get("/api/v1/auth/me", headers=H)
        assert r.status_code == 200 and r.json()["login"] == "sso:maria.souza" and r.json()["papel"] == "PLANTONISTA"
        assert r.json()["pode_escrever"] is True and "torre_csrf" in c.cookies
        assert c.get("/api/v1/viagens").status_code == 200          # a sessão criada vale sem reenviar o cabeçalho
        with pool.connection() as cx:
            assert cx.execute("SELECT perfil, tipo FROM usuario WHERE login='sso:maria.souza'").fetchone() == ("PLANTONISTA", "PESSOA")


def test_sso_ignora_cabecalho_de_origem_nao_confiavel(pool):
    with TestClient(create_app(cfg(auth_modo="cabecalho"), pool, monitor=False), client=("10.9.9.9", 1)) as c:
        assert c.get("/api/v1/auth/me", headers=H).status_code == 401      # alguém forjando o cabeçalho direto na porta da Torre


def test_sso_desligado_no_modo_local(pool):
    with TestClient(create_app(cfg(), pool, monitor=False), client=("127.0.0.1", 1)) as c:
        assert c.get("/api/v1/auth/me", headers=H).status_code == 401


@pytest.mark.parametrize("perfil,esperado", [("Supervisor", "SUPERVISOR"), ("Gestor", "GESTOR"), ("Administrador", "ADMIN"),
                                              ("Motorista", "VISUALIZADOR"), ("", "VISUALIZADOR")])
def test_mapeamento_de_perfil_e_menor_privilegio(pool, perfil, esperado):
    with TestClient(create_app(cfg(auth_modo="cabecalho"), pool, monitor=False), client=("127.0.0.1", 1)) as c:
        r = c.get("/api/v1/auth/me", headers={**H, "X-Remote-User": "u" + (perfil or "x"), "X-Remote-Perfil": perfil})
        assert r.json()["papel"] == esperado


def test_perfil_do_hospedeiro_e_atualizado_a_cada_sessao_e_login_local_nao_entra(pool):
    app = create_app(cfg(auth_modo="cabecalho"), pool, monitor=False)
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        c.get("/api/v1/auth/me", headers=H)
    with TestClient(app, client=("127.0.0.1", 1)) as c2:           # novo navegador, perfil mudou no hospedeiro
        assert c2.get("/api/v1/auth/me", headers={**H, "X-Remote-Perfil": "Supervisor"}).json()["papel"] == "SUPERVISOR"
        # a conta SSO tem senha aleatória: não dá para entrar com ela pelo formulário local
        assert c2.post("/api/v1/auth/login", json={"login": "sso:maria.souza", "senha": "qualquer"}).status_code == 401


def test_ping_para_o_atalho_da_rede(pool):
    with TestClient(create_app(cfg(), pool, monitor=False)) as c:
        r = c.get("/torre-ping")           # sem login: só a assinatura, nenhum dado
        assert r.status_code == 200 and r.json() == {"torre": "transbahia", "modulo": "viagens"}
