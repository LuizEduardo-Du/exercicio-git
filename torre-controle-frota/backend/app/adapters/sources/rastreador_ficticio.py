"""RASTREADOR FICTÍCIO — gera posições sintéticas ao longo do corredor demo. Substituir após a Fase 0."""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ...infra.demo_geo import CORREDOR, km_do_local
from .base import PosicaoBruta

L = CORREDOR.comprimento_km
H = timedelta(hours=1)


@dataclass
class Cenario:
    placa: str
    ha_h: float                      # CT-e autorizado há N horas (em relação à base)
    espera_h: float                  # espera no pátio depois do CT-e (99 = nunca sai)
    vel: float = 60.0
    paradas: list[tuple[float, float, str | None]] = field(default_factory=list)   # (km, duração h, macro)
    apagao: list[tuple[float, float, float | None]] = field(default_factory=list)  # (de h, até h, liberado em h | None)
    outlier_h: float | None = None   # um ponto ruim isolado (ruído de GPS)
    desvio: tuple[float, float, float] | None = None   # (km de, km até, deslocamento lateral em graus) — sai do corredor
    panico_h: float | None = None    # botão de pânico acionado nesta hora após o CT-e


CENARIOS = [
    Cenario("ABC1A23", 70, 9, 60, [(km_do_local("Posto Itaberaba"), 1.0, None),
                                    (km_do_local("Posto Fiscal Seabra"), 2.0, "FISCALIZACAO"),
                                    (km_do_local("Ponto de Parada Ibotirama"), 11.2, None)]),
    Cenario("DEF2B34", 40, 3, 55, [(300.0, 0.8, None), (km_do_local("Ponto de Parada Ibotirama"), 11.2, None)],
            apagao=[(6.0, 7.5, 8.5)], outlier_h=20.0),
    Cenario("GHI3C45", 10, 1, 60, [(120.0, 1.6, None)]),   # parada longa sem motivo → PENDENTE
    Cenario("JKL4D56", 2, 1.4, 60, panico_h=1.9),
    Cenario("VWX8H90", 6, 99),
    Cenario("PQR6F78", 15, 1, 60, apagao=[(14.4, 999, None)]),
    Cenario("YZA9I01", 0, 99),
    Cenario("BCD0J12", 0, 99),
    Cenario("EFG1K23", 20, 1, 62, [(km_do_local("Cliente Barreiras"), 1.5, None)]),
    Cenario("HIJ4M56", 7, 0.5, 60),                                           # 6,5 h de direção sem parar → limite excedido
    Cenario("LMN5N67", 9, 1, 55, [(380.0, 1.5, None)], desvio=(250.0, 450.0, 0.12)),  # parada fora de ponto autorizado + desvio
]


class RastreadorFicticio:
    nome = "rastreador-ficticio"

    def __init__(self, base: datetime, intervalo_min: int = 3, cenarios: list[Cenario] | None = None):
        self.base, self.passo = base, timedelta(minutes=intervalo_min)
        self.cenarios = cenarios if cenarios is not None else CENARIOS
        self._t0 = {c.placa: base - c.ha_h * H for c in self.cenarios}

    # --- trajetória determinística: km em função do tempo (horas após o CT-e) ---
    def _km(self, c: Cenario, h: float) -> tuple[float, bool, float]:
        """(km, parado?, duração do trecho parado em h)"""
        if h < c.espera_h:
            return 0.0, True, c.espera_h
        t, km = c.espera_h, 0.0
        for skm, dur, _m in sorted(c.paradas):
            t_chega = t + (skm - km) / c.vel
            if h < t_chega:
                return km + (h - t) * c.vel, False, 0.0
            if h < t_chega + dur:
                return skm, True, dur
            t, km = t_chega + dur, skm
        t_fim = t + (L - km) / c.vel
        if h < t_fim:
            return km + (h - t) * c.vel, False, 0.0
        return L, True, 99.0

    def _bruta(self, c: Cenario, t: datetime) -> PosicaoBruta:
        h = (t - self._t0[c.placa]).total_seconds() / 3600
        km, parado, dur = self._km(c, h)
        lat, lon = CORREDOR.ponto_em_km(km)
        j = zlib.crc32(f"{c.placa}{int(t.timestamp())}".encode())
        lat += ((j % 61) - 30) / 1e5 * 0.9
        lon += (((j >> 8) % 61) - 30) / 1e5 * 0.9
        if c.outlier_h is not None and abs(h - c.outlier_h) < 0.04:
            lat += 0.03
        if c.desvio and c.desvio[0] <= km <= c.desvio[1]:
            lat += c.desvio[2]
        macro = None
        for skm, d, m in c.paradas:
            if m and parado and abs(km - skm) < 0.01 and h - (self._t_inicio_parada(c, skm)) < 0.06:
                macro = m
        if c.panico_h is not None and abs(h - c.panico_h) < self.passo.total_seconds() / 7200:
            macro = "PANICO"
        vel = 0.0 if parado else c.vel + ((j >> 16) % 7) - 3
        return PosicaoBruta(c.placa, t, t + timedelta(seconds=20), lat, lon, round(vel, 1),
                            ignicao=(not parado) or dur < 0.2, macro=macro)

    def _t_inicio_parada(self, c: Cenario, skm: float) -> float:
        t, km = c.espera_h, 0.0
        for k, dur, _m in sorted(c.paradas):
            t_chega = t + (k - km) / c.vel
            if k == skm:
                return t_chega
            t, km = t_chega + dur, k
        return 0.0

    def ler(self, recebido_depois_de: datetime, agora: datetime) -> list[PosicaoBruta]:
        out: list[PosicaoBruta] = []
        for c in self.cenarios:
            t0 = self._t0[c.placa]
            t = self.base - timedelta(hours=c.ha_h + 4)
            t -= timedelta(seconds=(t - self.base).total_seconds() % self.passo.total_seconds())  # grade fixa
            while t <= agora:
                h = (t - t0).total_seconds() / 3600
                cai = next((a for a in c.apagao if a[0] <= h <= a[1]), None)
                libera = None if cai is None else (None if cai[2] is None else t0 + cai[2] * H)
                if cai is None or (libera is not None and libera <= agora):
                    p = self._bruta(c, t)
                    rec = max(p.recebido_em, libera) if libera else p.recebido_em
                    if recebido_depois_de < rec <= agora:
                        out.append(PosicaoBruta(p.placa, p.registrado_em, rec, p.lat, p.lon, p.vel, p.ignicao, None,
                                                p.macro))
                t += self.passo
        return out
