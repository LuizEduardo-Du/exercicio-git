"""Repositório em memória (Fase 1 demo). O PostgreSQL entra na Fase 2."""
from __future__ import annotations

from ...domain.modelos import Conflito, Viagem


class RepoMemoria:
    def __init__(self) -> None:
        self.viagens: dict[str, Viagem] = {}
        self.conflitos: dict[str, Conflito] = {}
        self.cte_para_viagem: dict[str, str] = {}   # chave CT-e -> viagem
        self.cte_vistos: set[str] = set()           # chave -> já tratado (viagem ou conflito)
        self.cte_cancelamento_aplicado: set[str] = set()
        self.proximo_numero = 1
        self.posicoes: dict[str, list] = {}   # viagem_id -> posições da janela de processamento
        self.macros: dict[str, list] = {}
        self.paradas_removidas: list[str] = []
        self.conformidade_dados: dict[str, list] = {}   # viagem_id -> [(item, referencia, validade)]
        self.registros_vistos: dict[str, object] = {}  # chave -> CteRegistro lido neste ciclo (para persistir documentos)

    def viagem_ativa_do_veiculo(self, placa: str) -> Viagem | None:
        for v in self.viagens.values():
            if v.placa == placa and v.ativa:
                return v
        return None

    def novo_numero(self) -> int:
        n = self.proximo_numero
        self.proximo_numero += 1
        return n

    def carregar_janela(self, torre, v) -> None:  # o repositório em memória não tem posições persistidas
        self.posicoes.setdefault(v.id, [])

    def carregar_conformidade(self, v) -> None:  # sem cadastro: tudo SEM_DADO
        self.conformidade_dados.setdefault(v.id, [])
