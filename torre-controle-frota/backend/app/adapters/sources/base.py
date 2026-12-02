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
    entregas_extra: tuple[str, ...] = ()  # nomes de locais (clientes) de entregas intermediárias
    reboques: tuple[str, ...] = ()        # placas dos reboques (bitrem etc.)
    produto: str | None = None
    numero_onu: str | None = None
    classe_risco: str | None = None


class SourceAdapter(Protocol):
    nome: str

    def ler(self, agora: datetime) -> list[CteRegistro]:
        """Somente leitura. Pode devolver registros já vistos: o consumidor é idempotente."""


@dataclass(frozen=True)
class PosicaoBruta:
    placa: str
    registrado_em: datetime   # hora do equipamento
    recebido_em: datetime     # quando chegou a nós (posição antiga pode chegar tarde)
    lat: float
    lon: float
    vel: float = 0.0
    ignicao: bool | None = None
    odometro_km: float | None = None
    macro: str | None = None  # só se o rastreador tiver teclado de macros (confirmar na Fase 0)


class RastreadorAdapter(Protocol):
    nome: str

    def ler(self, recebido_depois_de: datetime, agora: datetime) -> list[PosicaoBruta]:
        """Somente leitura. Posições com `recebido_em` em (recebido_depois_de, agora]."""
