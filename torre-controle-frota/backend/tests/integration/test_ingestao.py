from datetime import timedelta

import pytest

from app.domain.modelos import Fase, Situacao
from app.services.torre import VersaoConflitante


def viagem_do(torre, chave):
    return torre.repo.viagens[torre.repo.cte_para_viagem[chave]]


def conflitos(torre, tipo):
    return [c for c in torre.repo.conflitos.values() if c.tipo == tipo]


def test_todo_cte_vira_viagem_ou_conflito(torre):
    """Aceite da Fase 1: nenhum CT-e autorizado se perde."""
    for r in torre.fonte.ler(torre.clock()):
        assert r.chave in torre.repo.cte_vistos
        assert r.chave in torre.repo.cte_para_viagem or any(
            c.chave_cte == r.chave for c in torre.repo.conflitos.values()), r.chave


def test_regras_por_tipo(torre):
    v2 = viagem_do(torre, "CTE-0002")
    assert "CTE-0007" in v2.cte_chaves                      # complementar só vincula
    v4 = viagem_do(torre, "CTE-0004")
    assert "CTE-0008" in v4.cte_chaves and viagem_do(torre, "CTE-0008") is v4  # substituto herda
    assert v4.inicio_em == torre.clock() - timedelta(hours=2)  # início não muda
    assert len([v for v in torre.repo.viagens.values() if v.cte_chaves[0] == "CTE-0008"]) == 0


def test_conflitos_esperados(torre):
    assert len(conflitos(torre, "CTE_SEM_VEICULO")) == 1
    assert len(conflitos(torre, "VEICULO_COM_VIAGEM_ABERTA")) == 1
    assert len(conflitos(torre, "CTE_SEM_ROTA")) == 1
    assert len(conflitos(torre, "CTE_ORFAO")) == 1


def test_cancelamento_sem_movimento(torre):
    assert viagem_do(torre, "CTE-0009").fase == Fase.CANCELADA


def test_cancelamento_com_movimento_nao_cancela_sozinho(torre, relogio):
    v = viagem_do(torre, "CTE-0010")
    torre.mudar_fase_manual(v.id, Fase.EM_TRANSITO, "saiu", "plantonista", None)
    relogio.avancar(minutes=6)
    torre.ciclo()
    assert v.fase == Fase.EM_TRANSITO
    assert len(conflitos(torre, "CANCELAMENTO_COM_MOVIMENTO")) == 1


def test_contingencia_marca_inicio_estimado(torre):
    v = viagem_do(torre, "CTE-0012")
    assert v.snapshot.inicio_estimado and v.inicio_em == torre.clock() - timedelta(hours=6)


def test_idempotencia(torre):
    n_v, n_c, n_a = len(torre.repo.viagens), len(torre.repo.conflitos), len(torre.alertas.alertas)
    for _ in range(3):
        torre.ciclo()
    assert (len(torre.repo.viagens), len(torre.repo.conflitos), len(torre.alertas.alertas)) == (n_v, n_c, n_a)


def test_snapshot_nao_muda_com_parametros(torre):
    v = viagem_do(torre, "CTE-0003")
    prazo = v.prazo_contratual_em
    from app.domain.modelos import Rota
    torre.rotas_id["CAN-LEM"] = Rota("CAN-LEM", "a", "b", 10, 0)
    assert v.prazo_contratual_em == prazo


def test_chegada_de_novo_cte_em_tempo_real(torre, relogio):
    antes = len(torre.repo.viagens)
    relogio.avancar(minutes=6)
    torre.ciclo()
    assert len(torre.repo.viagens) == antes + 2


def test_situacoes_e_alertas_do_painel(torre):
    assert viagem_do(torre, "CTE-0001").calculo.situacao == Situacao.ATRASADA
    regras = {(a.regra, a.escopo) for a in torre.alertas.alertas.values()}
    assert ("PRAZO_ESTOURADO", f"viagem:{viagem_do(torre, 'CTE-0001').id}") in regras
    assert any(r == "CONFLITO_VINCULO" for r, _ in regras)
    assert any(r == "RISCO_ATRASO" for r, _ in regras)


def test_resolver_conflito_vincular(torre):
    c = conflitos(torre, "CTE_SEM_VEICULO")[0]
    torre.resolver_conflito(c.id, "VINCULAR", "placa informada pelo plantão", "p", "ZZZ9Z99", "Motorista X")
    assert viagem_do(torre, "CTE-0005").placa == "ZZZ9Z99"
    torre.ciclo()
    assert all(a.status == "RESOLVIDO" for a in torre.alertas.alertas.values() if a.escopo == f"conflito:{c.id}")


def test_resolver_conflito_fechar_anterior(torre):
    c = conflitos(torre, "VEICULO_COM_VIAGEM_ABERTA")[0]
    torre.resolver_conflito(c.id, "FECHAR_ANTERIOR_E_ABRIR", "viagem anterior já descarregou", "p")
    ant = viagem_do(torre, "CTE-0003")
    assert ant.fase == Fase.ENTREGUE and ant.chegada_fonte == "PRESUMIDA"
    assert viagem_do(torre, "CTE-0006").ativa


def test_baixa_manual_e_versao(torre):
    v = viagem_do(torre, "CTE-0004")
    with pytest.raises(VersaoConflitante):
        torre.mudar_fase_manual(v.id, Fase.ENTREGUE, "baixa", "p", version=99)
    torre.mudar_fase_manual(v.id, Fase.ENTREGUE, "baixa", "p", version=v.version)
    assert v.fase == Fase.ENTREGUE and v.chegada_fonte == "BAIXA_MANUAL"
    torre.ciclo()
    assert not any(a.status != "RESOLVIDO" and a.viagem_id == v.id for a in torre.alertas.alertas.values())


def test_fonte_fora_do_ar_nao_derruba(torre):
    class Quebrada:
        nome = "x"
        def ler(self, agora): raise RuntimeError("TTL fora do ar")
    torre.fonte = Quebrada()
    torre.ciclo()
    assert torre.erro_fonte == "TTL fora do ar" and torre.heartbeat_em is not None
