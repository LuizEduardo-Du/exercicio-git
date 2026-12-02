from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.sources.ttl_ficticio import TtlFicticio
from app.services.demo import ROTA_CAN_LEM
from app.services.torre import Torre

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


class Relogio:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def avancar(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def torre(relogio):
    t = Torre(TtlFicticio(T0), [ROTA_CAN_LEM], relogio)
    t.ciclo()
    return t
