"""TTL FICTÍCIO — dados sintéticos para a Fase 1. Substituir pelo adapter real após a Fase 0."""
from __future__ import annotations

from datetime import datetime, timedelta

from .base import CteRegistro

H = timedelta(hours=1)
CAN, LEM = "Candeias/BA", "Luís Eduardo Magalhães/BA"


class TtlFicticio:
    nome = "ttl-ficticio"

    def __init__(self, base: datetime):
        b = base
        r = []

        def c(chave, tipo="NORMAL", ha_h=0.0, **kw):
            aut = kw.pop("autorizado_em", b - ha_h * H)
            kw.setdefault("origem", CAN)
            kw.setdefault("destino", LEM)
            kw.setdefault("cliente", "Cliente Demo")
            r.append(CteRegistro(chave=f"CTE-{chave}", tipo=tipo, autorizado_em=aut,
                                 emissao_em=(aut or b) - timedelta(minutes=3), **kw))

        c("0001", ha_h=70, placa="ABC1A23", motorista="Motorista 01", produto="Etanol", numero_onu="1170", classe_risco="3")
        c("0002", ha_h=40, placa="DEF2B34", motorista="Motorista 02")      # em risco
        c("0003", ha_h=10, placa="GHI3C45", motorista="Motorista 03")
        c("0004", ha_h=2, placa="JKL4D56", motorista="Motorista 04", produto="Etanol", numero_onu="1170", classe_risco="3")
        c("0005", ha_h=30)                                                  # sem vínculo
        c("0006", ha_h=5, placa="GHI3C45", motorista="Motorista 03")       # veículo com viagem aberta
        c("0007", "COMPLEMENTAR", ha_h=39, referencia="CTE-0002")          # só vincula
        c("0008", "SUBSTITUTO", ha_h=1, referencia="CTE-0004", placa="JKL4D56", motorista="Motorista 04")
        c("0009", ha_h=20, placa="MNO5E67", motorista="Motorista 05", cancelado_em=b - 19 * H)  # cancelada sem movimento
        c("0010", ha_h=15, placa="PQR6F78", motorista="Motorista 06", cancelado_em=b + timedelta(minutes=5))
        c("0011", ha_h=8, placa="STU7G89", motorista="Motorista 07", origem="Feira de Santana/BA")  # sem rota
        c("0012", ha_h=0, autorizado_em=None, contingencia=True, placa="VWX8H90", motorista="Motorista 08")
        c("0013", "COMPLEMENTAR", ha_h=3, referencia="CTE-9999")           # órfão
        c("0014", ha_h=-0.03, placa="YZA9I01", motorista="Motorista 09")   # chega ~2 min após o início
        c("0015", ha_h=-0.08, placa="BCD0J12", motorista="Motorista 10")   # chega ~5 min após o início
        c("0017", ha_h=7, placa="HIJ4M56", motorista="Motorista 12", produto="Gasolina", numero_onu="1203", classe_risco="3")
        c("0018", ha_h=9, placa="LMN5N67", motorista="Motorista 13", produto="Diesel", numero_onu="1202", classe_risco="3")
        c("0016", ha_h=20, placa="EFG1K23", motorista="Motorista 11", reboques=("RBQ1A11", "RBQ2B22"),
          entregas_extra=("Cliente Barreiras",), produto="Diesel", numero_onu="1202", classe_risco="3")  # bitrem, 2 entregas
        # contingência: emitido há 6 h, sem autorização ainda
        r[11] = CteRegistro(chave="CTE-0012", tipo="NORMAL", origem=CAN, destino=LEM, cliente="Cliente Demo",
                            autorizado_em=None, emissao_em=b - 6 * H, contingencia=True,
                            placa="VWX8H90", motorista="Motorista 08")
        self._r = r

    def ler(self, agora: datetime) -> list[CteRegistro]:
        # só devolve o que já "existe" na fonte no instante `agora`
        return [x for x in self._r if (x.autorizado_em or x.emissao_em) <= agora]
