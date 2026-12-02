"""Incidentes (RF-21): agrupam os alertas de uma viagem; o plantonista trabalha o incidente, não cada alerta."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .modelos import ORDEM_SEV, Alerta, Severidade, novo_id


@dataclass
class Incidente:
    id: str
    viagem_id: str | None
    tipo: str                       # OPERACIONAL | EMERGENCIA | SISTEMA
    severidade_max: Severidade
    aberto_em: datetime
    status: str = "ABERTO"          # ABERTO | EM_TRATATIVA | RESOLVIDO
    responsavel: str | None = None
    resolvido_em: datetime | None = None
    resolucao: str | None = None


class GestorIncidentes:
    def __init__(self) -> None:
        self.incidentes: dict[str, Incidente] = {}

    def aberto(self, viagem_id: str | None, tipo: str) -> Incidente | None:
        return next((i for i in self.incidentes.values() if i.viagem_id == viagem_id and i.tipo == tipo and i.status != "RESOLVIDO"), None)

    def sincronizar(self, alertas: dict[str, Alerta], agora: datetime) -> None:
        """Liga cada alerta de viagem (≥ ATENÇÃO, ou emergência) ao incidente aberto dela; fecha o incidente quando não resta alerta."""
        for a in alertas.values():
            if a.status == "RESOLVIDO" or a.viagem_id is None:
                continue
            if a.severidade == Severidade.INFO and a.regra != "EMERGENCIA":
                continue  # alertas INFO não abrem incidente (só se juntam a um já aberto, abaixo)
            tipo = "EMERGENCIA" if a.regra == "EMERGENCIA" else "OPERACIONAL"
            inc = self.aberto(a.viagem_id, tipo)
            if inc is None:
                inc = Incidente(novo_id(), a.viagem_id, tipo, a.severidade, agora)
                self.incidentes[inc.id] = inc
            a.incidente_id = inc.id
            if ORDEM_SEV[a.severidade] > ORDEM_SEV[inc.severidade_max]:
                inc.severidade_max = a.severidade
        for a in alertas.values():  # INFO de uma viagem que já tem incidente aberto entra nele
            if a.status != "RESOLVIDO" and a.incidente_id is None and a.viagem_id and a.severidade == Severidade.INFO:
                inc = self.aberto(a.viagem_id, "OPERACIONAL")
                if inc is not None:
                    a.incidente_id = inc.id
        for inc in self.incidentes.values():
            if inc.status == "RESOLVIDO":
                continue
            seus = [a for a in alertas.values() if a.incidente_id == inc.id]
            if seus and all(a.status == "RESOLVIDO" for a in seus):
                inc.status, inc.resolvido_em, inc.resolucao = "RESOLVIDO", agora, "todos os alertas resolvidos"
            elif seus:
                inc.severidade_max = max((a.severidade for a in seus if a.status != "RESOLVIDO"),
                                         key=lambda s: ORDEM_SEV[s], default=inc.severidade_max)
