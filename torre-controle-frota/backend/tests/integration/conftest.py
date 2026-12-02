"""Fixtures com PostgreSQL+PostGIS reais (tools/dev_db.sh start). Pula se o banco não estiver no ar."""
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.config import Settings
from app.infra.db import criar_pool
from app.infra.migrar import migrar
from app.infra.seed_demo import semear
from tests.conftest import DSN_ADMIN, DSN_APP

DADOS = ("viagem_calculo, evento_viagem, alerta, conflito, documento_viagem, viagem, outbox_evento, auditoria, "
         "sessao, worker_heartbeat, execucao_ingestao, estado_demo, tratativa_alerta, incidente, conformidade_checagem, plantao, posicao, macro_rastreador")


@pytest.fixture(scope="session")
def banco():
    try:
        with psycopg.connect(DSN_ADMIN.replace("/torre_test", "/postgres"), autocommit=True) as c:
            c.execute("DROP DATABASE IF EXISTS torre_test WITH (FORCE)")
            c.execute("CREATE DATABASE torre_test")
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL de teste indisponível (rode tools/dev_db.sh start)")
    migrar(DSN_ADMIN)
    semear(DSN_ADMIN)
    return DSN_ADMIN


@pytest.fixture
def pool(banco):
    with psycopg.connect(banco, autocommit=True) as c:
        c.execute(f"TRUNCATE {DADOS} RESTART IDENTITY CASCADE")
        c.execute("UPDATE usuario SET falhas_login = 0, bloqueado_ate = NULL, ativo = true")
    p = criar_pool(DSN_APP)
    yield p
    p.close()


@pytest.fixture
def cfg():
    return Settings(db_dsn=DSN_APP, db_dsn_admin=DSN_ADMIN, ciclo_s=60)


@pytest.fixture
def cliente(pool, cfg):
    with TestClient(create_app(cfg, pool), client=("127.0.0.1", 50000)) as c:
        yield c


def entrar(c, login="plantonista", senha="plantao123"):
    r = c.post("/api/v1/auth/login", json={"login": login, "senha": senha})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    return r.json()
