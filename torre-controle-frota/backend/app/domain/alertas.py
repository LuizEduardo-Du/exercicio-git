"""Ciclo de vida de alertas por condição (§10.7): um aberto por (regra, escopo)."""
from __future__ import annotations

from datetime import datetime

from .modelos import ORDEM_SEV, Alerta, Severidade, novo_id

REGRAS = {
    # regra: (auto_resolve, descrição)   — §10.7
    "INICIO_ACOMPANHAMENTO": (True, "Viagem aberta a partir do CT-e"),
    "CONFLITO_VINCULO": (False, "CT-e não virou viagem; precisa decisão humana"),
    "CANCELAMENTO_COM_MOVIMENTO": (False, "CT-e cancelado com a viagem já em movimento"),
    "CONFORMIDADE_VENCIDA": (False, "MOPP/certificado vencido no gatilho"),
    "CONFORMIDADE_A_VENCER": (True, "MOPP/certificado a vencer ou sem dado"),
    "SEM_SAIDA_APOS_DOC": (True, "Documentada e ainda no pátio de origem"),
    "PARADA_PENDENTE": (True, "Parada sem classificação"),
    "APROXIMANDO_LIMITE_DIRECAO": (True, "Direção contínua perto do limite"),
    "DIRECAO_CONTINUA_EXCEDIDA": (False, "Direção contínua acima do limite (segurança)"),
    "DEGRAU_JORNADA": (True, "ETA exige um descanso de 11 h além do orçamento da rota"),
    "RISCO_ATRASO": (True, "Previsão indica risco de passar do prazo"),
    "ATRASO_PROVAVEL": (True, "ETA P50 acima do prazo contratual"),
    "PRAZO_ESTOURADO": (False, "Prazo contratual vencido"),
    "SEM_SINAL": (True, "Sem posição do rastreador"),
    "PARADA_LOCAL_NAO_AUTORIZADO": (True, "Parada longa fora de local autorizado para produtos perigosos"),
    "DESVIO_ROTA": (True, "Veículo fora do corredor da rota"),
    "CHEGADA_DESTINO": (True, "Chegou à geocerca do destino"),
    "PERMANENCIA_DESTINO": (True, "No destino há muito tempo sem baixa"),
    "EMERGENCIA": (False, "Emergência (pânico do rastreador ou registro manual)"),
    "FONTE_DEFASADA": (True, "Fonte de dados sem leitura recente"),
    "MOTOR_PARADO": (True, "Worker sem heartbeat"),
    "SLA_ABAIXO_DO_LEGAL": (False, "SLA abaixo do mínimo legal (calculadora de SLA — Fase 5)"),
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
        if a is not None and a.status == "ADIADO" and a.adiado_ate is not None and agora >= a.adiado_ate:
            a.status = "ABERTO"  # o adiamento venceu: volta para a fila
            a.historico.append(f"{agora.isoformat()} adiamento venceu")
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

    def adiar(self, alerta_id: str, motivo: str, ate: datetime, autor: str, agora: datetime, max_h: float) -> Alerta:
        a = self.alertas[alerta_id]
        if not motivo.strip():
            raise ValueError("motivo obrigatório")
        if a.status == "RESOLVIDO":
            raise ValueError("alerta já resolvido")
        if ate <= agora or (ate - agora).total_seconds() > max_h * 3600:
            raise ValueError(f"o adiamento deve ser futuro e de no máximo {max_h:g} h")
        a.status, a.adiado_ate, a.adiado_motivo = "ADIADO", ate, motivo
        a.historico.append(f"{agora.isoformat()} adiado por {autor} até {ate.isoformat()}: {motivo}")
        return a

    def tratativa(self, alerta_id: str, autor: str, acao: str, resultado: str | None, descricao: str | None,
                  agora: datetime) -> Alerta:
        if resultado not in (None, "ACIONAVEL", "FALSO_POSITIVO", "SEM_ACAO_NECESSARIA"):
            raise ValueError("resultado inválido")
        a = self.alertas[alerta_id]
        a.tratativas.append({"em": agora.isoformat(), "usuario": autor, "acao": acao, "resultado": resultado,
                             "descricao": descricao})
        a.historico.append(f"{agora.isoformat()} tratativa de {autor}: {acao}")
        return a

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
