"""Geometria sem dependências: distância, corredor da rota e progresso em km."""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

R_TERRA_M = 6_371_008.8


def distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_TERRA_M * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class Corredor:
    """Linha da rota. `progresso_km` projeta um ponto na linha (≈ ST_LineLocatePoint)."""
    pontos: tuple[tuple[float, float], ...]  # (lat, lon)

    @cached_property
    def _acum(self) -> list[float]:
        acum = [0.0]
        for a, b in zip(self.pontos, self.pontos[1:]):
            acum.append(acum[-1] + distancia_m(*a, *b) / 1000)
        return acum

    @property
    def comprimento_km(self) -> float:
        return self._acum[-1]

    def ponto_em_km(self, km: float) -> tuple[float, float]:
        acum = self._acum
        km = min(max(km, 0.0), acum[-1])
        for i in range(1, len(acum)):
            if km <= acum[i]:
                seg = acum[i] - acum[i - 1]
                f = 0.0 if seg == 0 else (km - acum[i - 1]) / seg
                (la, lo), (lb, lb2) = self.pontos[i - 1], self.pontos[i]
                return la + (lb - la) * f, lo + (lb2 - lo) * f
        return self.pontos[-1]

    def progresso_km(self, lat: float, lon: float) -> tuple[float, float]:
        """(km ao longo da linha, distância ao corredor em km) pelo segmento mais próximo."""
        acum, melhor = self._acum, (0.0, float("inf"))
        for i in range(1, len(self.pontos)):
            (la, lo), (lb, lb2) = self.pontos[i - 1], self.pontos[i]
            k = math.cos(math.radians((la + lb) / 2))        # projeção equirretangular local
            ax, ay, bx, by, px, py = lo * k, la, lb2 * k, lb, lon * k, lat
            dx, dy = bx - ax, by - ay
            f = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
            qlat, qlon = la + (lb - la) * f, lo + (lb2 - lo) * f
            d = distancia_m(lat, lon, qlat, qlon) / 1000
            if d < melhor[1]:
                melhor = (acum[i - 1] + (acum[i] - acum[i - 1]) * f, d)
        return melhor
