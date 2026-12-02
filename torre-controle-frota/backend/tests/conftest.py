from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.sources.ttl_ficticio import CAN, LEM, TtlFicticio
from app.domain.modelos import Rota
from app.services.torre import Torre

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
ROTA_CAN_LEM = Rota("CAN-LEM", CAN, LEM, sla_horas=48, tolerancia_horas=4,
                    historico_lead_time_h=(62, 68, 72, 74, 78, 84, 88, 92, 96))

DSN_ADMIN = "postgresql://postgres@localhost:5433/torre_test"
DSN_APP = "postgresql://torre_app:torre_app@localhost:5433/torre_test"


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
