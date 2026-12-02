"""Conformidade pré-viagem (RF-22): MOPP do motorista e certificados do equipamento. Sem dado ⇒ SEM_DADO, nunca OK."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class ItemConformidade:
    item: str          # MOPP | CIV | CIPP | CRLV  (lista final validada pelo SSMA)
    referencia: str    # nome do motorista ou placa
    validade: date | None
    status: str        # OK | A_VENCER | VENCIDO | SEM_DADO


def avaliar(itens: list[tuple[str, str, date | None]], hoje: date, aviso_dias: int) -> list[ItemConformidade]:
    out = []
    for item, ref, val in itens:
        if val is None:
            st = "SEM_DADO"
        elif val < hoje:
            st = "VENCIDO"
        elif (val - hoje).days < aviso_dias:
            st = "A_VENCER"
        else:
            st = "OK"
        out.append(ItemConformidade(item, ref, val, st))
    return out
