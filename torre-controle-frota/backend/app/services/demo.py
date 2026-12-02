"""Monta a Torre com dados FICTÍCIOS (TTL simulado, rota Candeias → LEM)."""
from __future__ import annotations

from datetime import datetime, timezone

from ..adapters.sources.ttl_ficticio import CAN, LEM, TtlFicticio
from ..domain.modelos import Rota
from .torre import Torre

ROTA_CAN_LEM = Rota("CAN-LEM", CAN, LEM, sla_horas=48, tolerancia_horas=4,
                    historico_lead_time_h=(62, 68, 72, 74, 78, 84, 88, 92, 96))


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def criar_torre_demo() -> Torre:
    return Torre(TtlFicticio(agora_utc()), [ROTA_CAN_LEM], agora_utc)
