"""Modelos de GPS e paradas (Fase 3)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from .modelos import novo_id


class Movimento(str, Enum):
    EM_MOVIMENTO = "EM_MOVIMENTO"
    PARADO = "PARADO"
    SEM_SINAL = "SEM_SINAL"
    DESCONHECIDO = "DESCONHECIDO"


@dataclass(frozen=True)
class Posicao:
    t: datetime  # hora do equipamento (registrado_em)
    lat: float
    lon: float
    vel: float = 0.0
    ignicao: bool | None = None


@dataclass(frozen=True)
class Macro:
    t: datetime
    codigo: str  # REFEICAO | DESCANSO | FISCALIZACAO | PANE | ABASTECIMENTO ...


@dataclass(frozen=True)
class Local:
    id: str
    nome: str
    tipo: str  # BASE CLIENTE POSTO PONTO_PARADA POSTO_FISCAL OFICINA OUTRO
    lat: float
    lon: float
    raio_m: int
    autorizado_pd: bool = False


CATEGORIAS = ("ORCADA", "EXTRAORDINARIA_JUSTIFICADA", "NAO_JUSTIFICADA", "PENDENTE")
MOTIVOS_POR_CATEGORIA = {
    "ORCADA": {"DESCANSO_INTERJORNADA", "PAUSA_DIRECAO", "REFEICAO", "ABASTECIMENTO", "DESCARGA"},
    "EXTRAORDINARIA_JUSTIFICADA": {"FISCALIZACAO", "PANE", "CLIMA", "INTERDICAO_VIA", "ACIDENTE", "EMERGENCIA",
                                   "FILA_CLIENTE", "DESCANSO_INTERJORNADA"},
    "NAO_JUSTIFICADA": {"OUTRO", "ESPERA_ORIGEM", "FILA_CLIENTE", "PAUSA_DIRECAO", "REFEICAO", "ABASTECIMENTO"},
    "PENDENTE": {"ESPERA_ORIGEM", "DESCANSO_INTERJORNADA"},
}
# tempo de espera conta na jornada (ADI 5322)
MOTIVOS_ESPERA = {"FILA_CLIENTE", "ESPERA_ORIGEM", "DESCARGA"}


@dataclass
class Parada:
    id: str
    inicio_em: datetime
    fim_em: datetime | None  # None = parada em andamento
    lat: float
    lon: float
    categoria: str = "PENDENTE"
    motivo: str | None = None
    local_id: str | None = None
    causa_parada_id: str | None = None
    classificado_por: str | None = None  # SISTEMA | MACRO | PLANTONISTA
    classificado_autor: str | None = None
    classificado_em: datetime | None = None
    observacao: str | None = None

    @property
    def manual(self) -> bool:
        return self.classificado_por == "PLANTONISTA"

    def duracao_min(self, agora: datetime) -> float:
        return max(0.0, ((self.fim_em or agora) - self.inicio_em).total_seconds() / 60)


@dataclass
class Entrega:
    sequencia: int
    nome: str
    local_id: str | None
    cliente: str | None = None
    chegada_em: datetime | None = None
    fim_descarga_em: datetime | None = None
    status: str = "PENDENTE"  # PENDENTE | NO_LOCAL | CONCLUIDA | CANCELADA


@dataclass
class ParadaDetectada:
    inicio_em: datetime
    fim_em: datetime | None
    lat: float
    lon: float
    macro: str | None = None
    id: str = field(default_factory=novo_id)
