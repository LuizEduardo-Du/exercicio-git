"""Casos de uso da Torre Mínima: ingestão (RF-02/17/18), ciclo de cálculo e ações do plantonista."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from ..adapters.repositories.memoria import RepoMemoria
from ..adapters.sources.base import CteRegistro, SourceAdapter
from ..domain.alertas import MotorAlertas
from ..domain.modelos import (
    Conflito,
    EventoViagem,
    Fase,
    Parametros,
    Rota,
    Severidade,
    Situacao,
    Snapshot,
    Viagem,
    novo_id,
)
from ..domain.prazo import recalcular


class VersaoConflitante(Exception):
    pass


class Torre:
    def __init__(self, fonte: SourceAdapter, rotas: list[Rota], clock: Callable[[], datetime],
                 params: Parametros | None = None):
        self.fonte, self.clock = fonte, clock
        self.params = params or Parametros()
        self.rotas = {(r.origem, r.destino): r for r in rotas}
        self.rotas_id = {r.id: r for r in rotas}
        self.repo = RepoMemoria()
        self.alertas = MotorAlertas(self.params.ciclos_confirmacao)
        self.heartbeat_em: datetime | None = None
        self.ultima_duracao_ms = 0
        self.ultima_leitura_ok_em: datetime | None = None
        self.erro_fonte: str | None = None
        self.ultima_ingestao: dict | None = None

    # ---------------------------------------------------------------- ingestão
    def ingerir(self) -> None:
        agora = self.clock()
        try:
            registros = self.fonte.ler(agora)
        except Exception as e:  # fonte fora do ar não derruba o motor
            self.erro_fonte = str(e)
            self.ultima_ingestao = {"lidos": 0, "erro": str(e)}
            return
        self.erro_fonte, self.ultima_leitura_ok_em = None, agora
        self.ultima_ingestao = {"lidos": len(registros), "erro": None}
        for r in sorted(registros, key=lambda x: x.autorizado_em or x.emissao_em):
            self._processar(r, agora)

    def _conflito(self, tipo: str, r: CteRegistro, desc: str, agora: datetime, **extra) -> None:
        c = Conflito(novo_id(), tipo, r.chave, desc, agora, {"registro": r, **extra})
        self.repo.conflitos[c.id] = c
        self.repo.cte_vistos.add(r.chave)

    def _processar(self, r: CteRegistro, agora: datetime) -> None:
        self.repo.registros_vistos[r.chave] = r
        if r.chave in self.repo.cte_vistos:
            self._aplicar_cancelamento(r, agora)
            return
        if r.tipo == "COMPLEMENTAR":  # nunca abre viagem; só vincula
            vid = self.repo.cte_para_viagem.get(r.referencia or "")
            if vid is None:
                self._conflito("CTE_ORFAO", r, f"Complementar sem viagem para {r.referencia}", agora)
                return
            self._vincular(r, self.repo.viagens[vid], agora, "CT-e complementar vinculado")
            return
        if r.tipo == "SUBSTITUTO":  # herda a viagem; inicio_em não muda
            vid = self.repo.cte_para_viagem.get(r.referencia or "")
            if vid is not None:
                self._vincular(r, self.repo.viagens[vid], agora, f"CT-e substitui {r.referencia}")
                return
        self._abrir(r, r.placa, r.motorista, agora)
        self._aplicar_cancelamento(r, agora)

    def _vincular(self, r: CteRegistro, v: Viagem, agora: datetime, motivo: str) -> None:
        v.cte_chaves.append(r.chave)
        v.eventos.append(EventoViagem(agora, "CTE", f"{motivo}: {r.chave}"))
        self.repo.cte_para_viagem[r.chave] = v.id
        self.repo.cte_vistos.add(r.chave)

    def _abrir(self, r: CteRegistro, placa: str | None, motorista: str | None, agora: datetime,
               fechar_anterior: bool = False, autor: str = "sistema") -> Viagem | None:
        rota = self.rotas.get((r.origem, r.destino))
        if rota is None:
            self._conflito("CTE_SEM_ROTA", r, f"Sem rota cadastrada para {r.origem} → {r.destino}", agora)
            return None
        if not placa:
            self._conflito("CTE_SEM_VEICULO", r, "CT-e sem vínculo com veículo/motorista", agora)
            return None
        ativa = self.repo.viagem_ativa_do_veiculo(placa)
        if ativa is not None:
            if fechar_anterior or ativa.fase == Fase.NO_DESTINO:
                ativa.mudar_fase(Fase.ENTREGUE, f"chegada presumida: novo CT-e {r.chave}", autor, agora,
                                 fonte="PRESUMIDA")
            else:
                self._conflito("VEICULO_COM_VIAGEM_ABERTA", r,
                               f"{placa} já tem a viagem #{ativa.numero} ativa ({ativa.fase.value})",
                               agora, viagem_ativa=ativa.id)
                return None
        p = self.params
        inicio = r.autorizado_em or r.emissao_em
        snap = Snapshot(rota.sla_horas, rota.tolerancia_horas, p.margem_risco_h, p.histerese_risco_h,
                        p.ciclos_confirmacao, p.versao_regras, inicio_estimado=r.autorizado_em is None)
        v = Viagem(novo_id(), self.repo.novo_numero(), rota.id, placa, motorista or "—", [r.chave],
                   inicio, snap)
        v.eventos.append(EventoViagem(agora, "ABERTURA", f"Aberta pelo CT-e {r.chave}"
                                      + (" (início estimado: contingência)" if snap.inicio_estimado else ""), autor))
        self.repo.viagens[v.id] = v
        self.repo.cte_para_viagem[r.chave] = v.id
        self.repo.cte_vistos.add(r.chave)
        self.alertas.avaliar("INICIO_ACOMPANHAMENTO", f"viagem:{v.id}", True, Severidade.INFO,
                             f"Viagem #{v.numero} aberta ({placa})", agora, v.id)
        return v

    def _aplicar_cancelamento(self, r: CteRegistro, agora: datetime) -> None:
        if not r.cancelado_em or r.cancelado_em > agora or r.chave in self.repo.cte_cancelamento_aplicado:
            return
        vid = self.repo.cte_para_viagem.get(r.chave)
        if vid is None:
            return
        v = self.repo.viagens[vid]
        self.repo.cte_cancelamento_aplicado.add(r.chave)
        if not v.ativa:
            return
        if v.fase == Fase.DOCUMENTADA and len(v.cte_chaves) == 1:
            v.mudar_fase(Fase.CANCELADA, f"CT-e {r.chave} cancelado sem movimento", "sistema", agora)
        else:  # nunca cancela sozinho um caminhão que já andou
            self._conflito("CANCELAMENTO_COM_MOVIMENTO", r,
                           f"CT-e {r.chave} cancelado com a viagem #{v.numero} em {v.fase.value}",
                           agora, viagem=v.id)

    # ---------------------------------------------------------------- ciclo
    def ciclo(self) -> None:
        t0 = self.clock()
        self.ingerir()
        agora = self.clock()
        for v in self.repo.viagens.values():
            esc = f"viagem:{v.id}"
            if not v.ativa:
                self.alertas.resolver_do_escopo(esc, f"viagem {v.fase.value.lower()}", agora)
                continue
            c = recalcular(v, self.rotas_id[v.rota_id], agora)
            recente = (agora - v.eventos[0].em) < timedelta(minutes=30)
            self.alertas.avaliar("INICIO_ACOMPANHAMENTO", esc, recente, Severidade.INFO,
                                 f"Viagem #{v.numero} aberta ({v.placa})", agora, v.id)
            self.alertas.avaliar("RISCO_ATRASO", esc, c.situacao == Situacao.EM_RISCO, Severidade.ATENCAO,
                                 f"#{v.numero} {v.placa}: ETA P80 {c.eta_p80:%d/%m %H:%M} UTC "
                                 f"passa da margem do prazo", agora, v.id)
            self.alertas.avaliar("PRAZO_ESTOURADO", esc, c.situacao == Situacao.ATRASADA, Severidade.CRITICO,
                                 f"#{v.numero} {v.placa}: prazo contratual vencido", agora, v.id)
        for cf in self.repo.conflitos.values():
            esc = f"conflito:{cf.id}"
            if cf.status == "ABERTO":
                self.alertas.avaliar("CONFLITO_VINCULO", esc, True, Severidade.CRITICO,
                                     f"{cf.tipo}: {cf.descricao}", agora)
            else:
                self.alertas.resolver_do_escopo(esc, "conflito resolvido", agora)
        self.heartbeat_em = self.clock()
        self.ultima_duracao_ms = int((self.heartbeat_em - t0).total_seconds() * 1000)

    # ---------------------------------------------------------------- ações humanas
    def mudar_fase_manual(self, viagem_id: str, nova: Fase, motivo: str, autor: str,
                          version: int | None) -> Viagem:
        v = self.repo.viagens[viagem_id]
        if version is not None and version != v.version:
            raise VersaoConflitante(f"viagem na versão {v.version}, recebido {version}")
        v.mudar_fase(nova, motivo, autor, self.clock(), fonte="BAIXA_MANUAL")
        recalcular(v, self.rotas_id[v.rota_id], self.clock())
        return v

    def resolver_conflito(self, conflito_id: str, acao: str, motivo: str, autor: str,
                          placa: str | None = None, motorista: str | None = None) -> Conflito:
        cf = self.repo.conflitos[conflito_id]
        if cf.status != "ABERTO":
            raise ValueError("conflito já resolvido")
        if not motivo.strip():
            raise ValueError("motivo obrigatório")
        agora = self.clock()
        r: CteRegistro = cf.payload["registro"]
        if acao == "VINCULAR":
            if not placa:
                raise ValueError("informe a placa")
            if self._abrir(r, placa, motorista, agora, autor=autor) is None:
                raise ValueError("não foi possível abrir a viagem com esse vínculo (novo conflito criado)")
        elif acao == "FECHAR_ANTERIOR_E_ABRIR":
            if self._abrir(r, r.placa, r.motorista, agora, fechar_anterior=True, autor=autor) is None:
                raise ValueError("falha ao abrir a nova viagem")
        elif acao == "CANCELAR_VIAGEM":
            v = self.repo.viagens[cf.payload["viagem"]]
            v.mudar_fase(Fase.CANCELADA, motivo, autor, agora)
        elif acao not in ("DESCARTAR", "MANTER_VIAGEM"):
            raise ValueError(f"ação desconhecida: {acao}")
        cf.status, cf.resolvido_em, cf.resolucao, cf.resolvido_por = "RESOLVIDO", agora, f"{acao}: {motivo}", autor
        self.alertas.resolver_do_escopo(f"conflito:{cf.id}", f"{acao}: {motivo}", agora)
        return cf

    # ---------------------------------------------------------------- consultas
    def resumo(self) -> dict:
        ativas = [v for v in self.repo.viagens.values() if v.ativa]
        por_sit = {s.value: 0 for s in Situacao}
        for v in ativas:
            por_sit[v.calculo.situacao.value] += 1
        agora = self.clock()
        idade_hb = (agora - self.heartbeat_em).total_seconds() if self.heartbeat_em else None
        return {
            "viagens_ativas": len(ativas), "por_situacao": por_sit,
            "conflitos_abertos": sum(c.status == "ABERTO" for c in self.repo.conflitos.values()),
            "alertas_criticos_abertos": sum(a.severidade == Severidade.CRITICO and a.status != "RESOLVIDO"
                                            for a in self.alertas.alertas.values()),
            "fonte": {"nome": self.fonte.nome, "ultima_leitura_ok_em": self.ultima_leitura_ok_em,
                      "erro": self.erro_fonte},
            "motor": {"heartbeat_em": self.heartbeat_em, "idade_s": idade_hb, "duracao_ms": self.ultima_duracao_ms},
        }
