from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class CteRegistro:
    chave: str
    tipo: str  # NORMAL | COMPLEMENTAR | SUBSTITUTO
    origem: str
    destino: str
    cliente: str
    autorizado_em: datetime | None  # None em contingência ainda sem autorização
    emissao_em: datetime
    cancelado_em: datetime | None = None
    referencia: str | None = None  # complementar/substituto: chave do CT-e original
    placa: str | None = None  # vínculo resolvido pela fonte (TTL/MDF-e); None = sem vínculo
    motorista: str | None = None
    contingencia: bool = False


class SourceAdapter(Protocol):
    nome: str

    def ler(self, agora: datetime) -> list[CteRegistro]:
        """Somente leitura. Pode devolver registros já vistos: o consumidor é idempotente."""
