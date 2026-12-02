"""Ciclo de vida de alertas por condição (§10.7): um aberto por (regra, escopo)."""
from __future__ import annotations

from datetime import datetime

from .modelos import ORDEM_SEV, Alerta, Severidade, novo_id

REGRAS = {
    # regra: (auto_resolve, descrição)
    "INICIO_ACOMPANHAMENTO": (True, "Viagem aberta a partir do CT-e"),
    "CONFLITO_VINCULO": (False, "CT-e não virou viagem; precisa decisão humana"),
    "RISCO_ATRASO": (True, "Previsão indica risco de passar do prazo"),
    "PRAZO_ESTOURADO": (False, "Prazo contratual vencido"),
    "SEM_SAIDA_APOS_DOC": (True, "Documentada e ainda no pátio de origem"),
    "SEM_SINAL": (True, "Sem posição do rastreador"),
    "PARADA_PENDENTE": (True, "Parada sem classificação"),
    "CHEGADA_DESTINO": (True, "Chegou à geocerca do destino"),
    "PERMANENCIA_DESTINO": (True, "No destino há muito tempo sem baixa"),
}


class MotorAlertas:
    def __init__(self, ciclos_confirmacao: int = 3):
        self.alertas: dict[str, Alerta] = {}
        self.ciclos_confirmacao = ciclos_confirmacao

    def _aberto(self, regra: str, escopo: str) -> Alerta | None:
        for a in self.alertas.values():
            if a.regra == regra and a.escopo == escopo and a.status != "RESOLVIDO":
                return a
        return None

    def avaliar(self, regra: str, escopo: str, condicao: bool, severidade: Severidade,
                mensagem: str, agora: datetime, viagem_id: str | None = None) -> Alerta | None:
        auto, _ = REGRAS[regra]
        a = self._aberto(regra, escopo)
        if condicao:
            if a is None:  # novo (ou reabertura: o resolvido fica no histórico)
                a = Alerta(novo_id(), regra, escopo, severidade, mensagem, agora, viagem_id,
                           ultima_avaliacao_em=agora)
                a.historico.append(f"{agora.isoformat()} aberto ({severidade.value})")
                self.alertas[a.id] = a
                return a
            a.condicao_ativa, a.ciclos_falsos, a.ultima_avaliacao_em = True, 0, agora
            a.mensagem = mensagem
            if ORDEM_SEV[severidade] > ORDEM_SEV[a.severidade]:
                a.severidade = severidade
                a.historico.append(f"{agora.isoformat()} severidade → {severidade.value}")
            return a
        if a is not None:
            a.ultima_avaliacao_em = agora
            a.ciclos_falsos += 1
            if a.ciclos_falsos >= self.ciclos_confirmacao:
                a.condicao_ativa = False
                if auto:
                    self._resolver(a, "condição encerrada (automático)", "sistema", agora)
        return a

    def _resolver(self, a: Alerta, motivo: str, autor: str, agora: datetime) -> None:
        a.status, a.resolvido_em, a.resolucao = "RESOLVIDO", agora, motivo
        a.historico.append(f"{agora.isoformat()} resolvido por {autor}: {motivo}")

    def reconhecer(self, alerta_id: str, autor: str, agora: datetime) -> Alerta:
        a = self.alertas[alerta_id]
        if a.status == "ABERTO":
            a.status, a.reconhecido_por, a.reconhecido_em = "RECONHECIDO", autor, agora
            a.historico.append(f"{agora.isoformat()} ACK por {autor}")
        return a

    def resolver(self, alerta_id: str, motivo: str, autor: str, agora: datetime) -> Alerta:
        a = self.alertas[alerta_id]
        if not motivo.strip():
            raise ValueError("motivo obrigatório")
        if a.status != "RESOLVIDO":
            self._resolver(a, motivo, autor, agora)
        return a

    def resolver_do_escopo(self, escopo: str, motivo: str, agora: datetime) -> None:
        for a in list(self.alertas.values()):
            if a.escopo == escopo and a.status != "RESOLVIDO":
                self._resolver(a, motivo, "sistema", agora)
