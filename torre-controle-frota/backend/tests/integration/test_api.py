import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from tests.conftest import Relogio, T0
from app.adapters.sources.ttl_ficticio import TtlFicticio
from app.services.demo import ROTA_CAN_LEM
from app.services.torre import Torre


@pytest.fixture
def client():
    t = Torre(TtlFicticio(T0), [ROTA_CAN_LEM], Relogio())
    with TestClient(create_app(t, iniciar_ciclo=False)) as c:
        yield c


def entrar(c, login="plantonista", senha="plantao123"):
    assert c.post("/api/v1/auth/login", json={"login": login, "senha": senha}).status_code == 200


def test_exige_login(client):
    r = client.get("/api/v1/viagens")
    assert r.status_code == 401 and r.headers["content-type"].startswith("application/problem+json")


def test_login_invalido(client):
    assert client.post("/api/v1/auth/login", json={"login": "plantonista", "senha": "x"}).status_code == 401


def test_listagem_e_resumo(client):
    entrar(client)
    vs = client.get("/api/v1/viagens").json()
    assert len(vs) >= 5 and vs[0]["calculo"]["pct_sla"] >= vs[-1]["calculo"]["pct_sla"]
    assert {"verde", "amarelo", "vermelho"} >= {v["cor"] for v in vs}
    assert client.get("/api/v1/dashboard/resumo").json()["conflitos_abertos"] == 4
    assert client.get("/api/v1/health").json()["motor_ok"] is True


def test_baixa_com_etag(client):
    entrar(client)
    v = client.get("/api/v1/viagens").json()[0]
    r = client.patch(f"/api/v1/viagens/{v['id']}/fase", json={"fase": "ENTREGUE", "motivo": "baixa"},
                     headers={"If-Match": '"999"'})
    assert r.status_code == 412
    r = client.patch(f"/api/v1/viagens/{v['id']}/fase", json={"fase": "ENTREGUE", "motivo": "baixa"},
                     headers={"If-Match": f'"{v["version"]}"'})
    assert r.status_code == 200 and r.json()["fase"] == "ENTREGUE"
    r = client.patch(f"/api/v1/viagens/{v['id']}/fase", json={"fase": "EM_TRANSITO", "motivo": "volta"})
    assert r.status_code == 422


def test_conta_tv_somente_leitura(client):
    entrar(client, "tv", "tv-sala-123")
    assert client.get("/api/v1/viagens").status_code == 200
    a = client.get("/api/v1/alertas").json()[0]
    assert client.post(f"/api/v1/alertas/{a['id']}/reconhecer").status_code == 403


def test_ack_e_resolucao_de_alerta(client):
    entrar(client)
    a = client.get("/api/v1/alertas").json()[0]
    assert a["severidade"] == "CRITICO"
    assert client.post(f"/api/v1/alertas/{a['id']}/reconhecer").json()["status"] == "RECONHECIDO"
    assert client.post(f"/api/v1/alertas/{a['id']}/resolver", json={"motivo": ""}).status_code == 422
    assert client.post(f"/api/v1/alertas/{a['id']}/resolver", json={"motivo": "ok"}).json()["status"] == "RESOLVIDO"


def test_resolver_conflito_pela_api(client):
    entrar(client)
    cs = client.get("/api/v1/conflitos", params={"status": "ABERTO"}).json()
    sem = next(c for c in cs if c["tipo"] == "CTE_SEM_VEICULO")
    r = client.post(f"/api/v1/conflitos/{sem['id']}/resolver",
                    json={"acao": "VINCULAR", "motivo": "confirmado", "placa": "ZZZ9Z99", "motorista": "X"})
    assert r.status_code == 200
