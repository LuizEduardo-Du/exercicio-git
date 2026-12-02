"""Modelos de domínio da Torre Mínima (Fase 1). Sem dependência de framework."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any


class Fase(str, Enum):
    DOCUMENTADA = "DOCUMENTADA"
    EM_TRANSITO = "EM_TRANSITO"
    NO_DESTINO = "NO_DESTINO"
    ENTREGUE = "ENTREGUE"
    CANCELADA = "CANCELADA"


FASES_ATIVAS = {Fase.DOCUMENTADA, Fase.EM_TRANSITO, Fase.NO_DESTINO}

TRANSICOES: dict[Fase, set[Fase]] = {
    Fase.DOCUMENTADA: {Fase.EM_TRANSITO, Fase.NO_DESTINO, Fase.ENTREGUE, Fase.CANCELADA},
    Fase.EM_TRANSITO: {Fase.NO_DESTINO, Fase.ENTREGUE, Fase.CANCELADA},
    Fase.NO_DESTINO: {Fase.ENTREGUE, Fase.CANCELADA},
    Fase.ENTREGUE: set(),
    Fase.CANCELADA: set(),
}


class Situacao(str, Enum):
    NO_PRAZO = "NO_PRAZO"
    EM_RISCO = "EM_RISCO"
    ATRASADA = "ATRASADA"


class Severidade(str, Enum):
    INFO = "INFO"
    ATENCAO = "ATENCAO"
    CRITICO = "CRITICO"


ORDEM_SEV = {Severidade.INFO: 0, Severidade.ATENCAO: 1, Severidade.CRITICO: 2}


class TransicaoInvalida(Exception):
    pass


def novo_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True)
class Rota:
    id: str
    origem: str
    destino: str
    sla_horas: float
    tolerancia_horas: float
    # lead times históricos (h) usados no ETA sem GPS (modo SO_TEMPO)
    historico_lead_time_h: tuple[float, ...] = ()
    origem_local_id: str | None = None
    destino_local_id: str | None = None
    corredor: tuple[tuple[float, float], ...] = ()  # (lat, lon)
    velocidade_p50_kmh: float | None = None
    velocidade_p20_kmh: float | None = None


@dataclass
class Parametros:
    """Valores iniciais; na Fase 2 vêm da tabela `parametro` versionada."""
    margem_risco_h: float = 6.0
    histerese_risco_h: float = 2.0
    ciclos_confirmacao: int = 3
    sem_saida_apos_doc_min: int = 60
    fechamento_presumido_h: float = 2.0
    # --- GPS e paradas (Fase 3) ---
    parada_raio_m: int = 150
    parada_min_minutos: int = 15
    saida_parada_posicoes: int = 3
    vel_parada_kmh: float = 5.0
    sem_sinal_min: int = 30
    sem_sinal_critico_min: int = 90
    saida_km: float = 2.0
    saida_posicoes_confirmacao: int = 3
    chegada_posicoes_confirmacao: int = 2
    raio_local_padrao_m: int = 500
    descanso_interjornada_min: int = 660          # 11 h contínuas (parâmetro legal — validar com o jurídico)
    pausa_direcao_min: int = 30
    pausa_max_min: int = 90
    pausa_janela_min: int = 120
    abastecimento_max_min: int = 45
    descansos_orcados: int = 1                    # descansos de 11 h previstos no SLA da rota
    parada_pendente_atencao_min: int = 45
    parada_pendente_critico_min: int = 120
    permanencia_destino_h: float = 4.0
    janela_pre_cte_h: float = 12.0                # posições antes do CT-e (origem da espera)
    # --- Motor de prazo (Fase 4) ---
    direcao_continua_max_min: int = 330           # CTB art. 67-C  (parâmetro legal — validar com o jurídico)
    aprox_limite_direcao_min: int = 300
    jornada_normal_min: int = 480                 # CLT 235-C
    horas_extras_max_min: int = 120               # até 4 h só se a convenção prever
    refeicao_min: int = 60
    refeicao_apos_trabalho_min: int = 360
    tempo_espera_conta_jornada: bool = True       # ADI 5322
    jornada_consumida_inicio_min: int = 60        # quando não se sabe a que horas a jornada começou (marca "incerta")
    velocidade_padrao_kmh: float = 55.0
    janela_velocidade_h: float = 3.0
    amostra_velocidade_min: int = 8
    passo_sim_min: int = 15
    parada_nao_autorizada_min: int = 30
    desvio_posicoes: int = 3
    corredor_buffer_km: float = 5.0
    fonte_defasada_min: int = 10
    fonte_defasada_critico_min: int = 30
    escalonamento_min: int = 15
    adiamento_max_h: float = 4.0
    conformidade_aviso_dias: int = 30
    motor_parado_ciclos: int = 3
    contatos_emergencia: list[Any] = field(default_factory=lambda: [
        {"nome": "Bombeiros", "telefone": "193"}, {"nome": "SAMU", "telefone": "192"},
        {"nome": "Polícia Rodoviária Federal", "telefone": "191"}])
    versao_regras: str = "fase4"


@dataclass
class Snapshot:
    sla_horas: float
    tolerancia_horas: float
    margem_risco_h: float
    histerese_risco_h: float
    ciclos_confirmacao: int
    versao_regras: str
    inicio_estimado: bool = False


@dataclass
class Calculo:
    pct_sla: float = 0.0
    horas_decorridas: float = 0.0
    eta_p50: datetime | None = None
    eta_p80: datetime | None = None
    modo_eta: str = "SO_TEMPO"
    situacao: Situacao = Situacao.NO_PRAZO
    ciclos_ok: int = 0
    calculado_em: datetime | None = None
    cascata: dict[str, float] = field(default_factory=dict)
    dados_defasados: bool = False
    degrau_previsto: bool = False
    jornada: dict[str, Any] = field(default_factory=dict)


@dataclass
class EventoViagem:
    em: datetime
    tipo: str
    detalhe: str
    autor: str = "sistema"


@dataclass
class Viagem:
    id: str
    numero: int
    rota_id: str
    placa: str
    motorista: str
    cte_chaves: list[str]
    inicio_em: datetime
    snapshot: Snapshot
    fase: Fase = Fase.DOCUMENTADA
    chegada_em: datetime | None = None
    chegada_fonte: str | None = None  # BAIXA_MANUAL | PRESUMIDA
    calculo: Calculo = field(default_factory=Calculo)
    eventos: list[EventoViagem] = field(default_factory=list)
    version: int = 1
    cliente: str | None = None
    # --- Fase 3 ---
    movimento: str = "DESCONHECIDO"
    saida_origem_em: datetime | None = None
    chegada_destino_em: datetime | None = None  # entrada na geocerca do último destino
    ultima_posicao_em: datetime | None = None
    ultima_lat: float | None = None
    ultima_lon: float | None = None
    km_percorridos: float | None = None
    km_restantes: float | None = None
    gps_ancora_em: datetime | None = None
    paradas: list[Any] = field(default_factory=list)
    entregas: list[Any] = field(default_factory=list)
    reboques: list[str] = field(default_factory=list)
    # --- Fase 4 ---
    produto: str | None = None
    numero_onu: str | None = None
    classe_risco: str | None = None
    vel_media_kmh: float | None = None
    desvio_consecutivo: int = 0
    emergencia_macro_em: datetime | None = None   # última macro de pânico já tratada
    conformidade: list[Any] = field(default_factory=list)

    @property
    def prazo_contratual_em(self) -> datetime:
        s = self.snapshot
        return self.inicio_em + timedelta(hours=s.sla_horas + s.tolerancia_horas)

    @property
    def prazo_ajustado_em(self) -> datetime:
        extra = sum(p.duracao_min(self.chegada_em or self.inicio_em) for p in self.paradas
                    if p.categoria == "EXTRAORDINARIA_JUSTIFICADA" and p.fim_em is not None)
        return self.prazo_contratual_em + timedelta(minutes=extra)

    @property
    def ativa(self) -> bool:
        return self.fase in FASES_ATIVAS

    def mudar_fase(self, nova: Fase, motivo: str, autor: str, agora: datetime,
                   fonte: str | None = None) -> None:
        """Única porta de transição de fase (§9.4)."""
        if nova not in TRANSICOES[self.fase]:
            raise TransicaoInvalida(f"{self.fase.value} → {nova.value} não é permitida")
        if not motivo.strip():
            raise TransicaoInvalida("motivo obrigatório")
        antiga = self.fase
        self.fase = nova
        if nova == Fase.ENTREGUE:
            self.chegada_em = agora
            self.chegada_fonte = fonte or "BAIXA_MANUAL"
        self.version += 1
        self.eventos.append(EventoViagem(agora, "FASE", f"{antiga.value} → {nova.value}: {motivo}", autor))


@dataclass
class Conflito:
    id: str
    tipo: str  # CTE_SEM_VEICULO | CTE_SEM_ROTA | VEICULO_COM_VIAGEM_ABERTA | CANCELAMENTO_COM_MOVIMENTO | CTE_ORFAO
    chave_cte: str
    descricao: str
    criado_em: datetime
    payload: dict[str, Any]
    status: str = "ABERTO"  # ABERTO | RESOLVIDO
    resolvido_em: datetime | None = None
    resolucao: str | None = None
    resolvido_por: str | None = None


@dataclass
class Alerta:
    id: str
    regra: str
    escopo: str  # "viagem:<id>" | "conflito:<id>"
    severidade: Severidade
    mensagem: str
    aberto_em: datetime
    viagem_id: str | None = None
    status: str = "ABERTO"  # ABERTO | RECONHECIDO | RESOLVIDO
    condicao_ativa: bool = True
    ciclos_falsos: int = 0
    ultima_avaliacao_em: datetime | None = None
    reconhecido_por: str | None = None
    reconhecido_em: datetime | None = None
    resolvido_em: datetime | None = None
    resolucao: str | None = None
    historico: list[str] = field(default_factory=list)
    incidente_id: str | None = None
    nivel_escalonamento: int = 0
    adiado_ate: datetime | None = None
    adiado_motivo: str | None = None
    contexto: dict[str, Any] = field(default_factory=dict)
    tratativas: list[dict[str, Any]] = field(default_factory=list)
