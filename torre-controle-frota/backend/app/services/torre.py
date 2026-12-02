"""Casos de uso da Torre Mínima: ingestão (RF-02/17/18), ciclo de cálculo e ações do plantonista."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from ..adapters.repositories.memoria import RepoMemoria
from ..adapters.sources.base import CteRegistro, SourceAdapter
from ..domain.alertas import MotorAlertas
from ..domain.gps import Entrega, Local
from ..domain.incidentes import GestorIncidentes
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
                 params: Parametros | None = None, locais: list[Local] | None = None):
        self.fonte, self.clock = fonte, clock
        self.locais: list[Local] = locais or []
        self.params = params or Parametros()
        self.incidentes = GestorIncidentes()
        self.cadeias: dict[str, list[str]] = {}       # regra -> cadeia de escalonamento (tabela regra_alerta)
        self.plantao_aberto = False
        self.fontes_ok: dict[str, datetime] = {}      # última leitura OK por fonte (execucao_ingestao)
        self.panico_pendente: list[str] = []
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
        v.cliente, v.reboques = r.cliente, list(r.reboques)
        v.produto, v.numero_onu, v.classe_risco = r.produto, r.numero_onu, r.classe_risco
        por_nome = {loc.nome: loc for loc in self.locais}
        for nome in r.entregas_extra:  # entregas intermediárias (multi-entrega, RF-26)
            if nome in por_nome:
                v.entregas.append(Entrega(len(v.entregas) + 1, nome, por_nome[nome].id, r.cliente))
        destino = next((loc for loc in self.locais if loc.id == rota.destino_local_id), None)
        if destino is not None:
            v.entregas.append(Entrega(len(v.entregas) + 1, destino.nome, destino.id, r.cliente))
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
            self._gps(v, agora)
            from . import motor
            jor, eta = motor.atualizar_eta(self, v, agora)
            c = recalcular(v, self.rotas_id[v.rota_id], agora, eta)
            motor.avaliar_conformidade_viagem(self, v, agora)
            motor.avaliar_regras(self, v, agora, jor)
            if not v.ativa:  # o GPS pode ter encerrado a fase (ex.: não ocorre hoje; proteção)
                continue
            recente = (agora - v.eventos[0].em) < timedelta(minutes=30)
            self.alertas.avaliar("INICIO_ACOMPANHAMENTO", esc, recente, Severidade.INFO,
                                 f"Viagem #{v.numero} aberta ({v.placa})", agora, v.id)
            self.alertas.avaliar("RISCO_ATRASO", esc, c.situacao == Situacao.EM_RISCO, Severidade.ATENCAO,
                                 f"#{v.numero} {v.placa}: ETA P80 {c.eta_p80:%d/%m %H:%M} UTC "
                                 f"passa da margem do prazo", agora, v.id)
            self.alertas.avaliar("PRAZO_ESTOURADO", esc, c.situacao == Situacao.ATRASADA, Severidade.CRITICO,
                                 f"#{v.numero} {v.placa}: prazo contratual vencido", agora, v.id)
        for vid in dict.fromkeys(self.panico_pendente):
            from . import motor
            motor.abrir_emergencia(self, vid, "RASTREADOR", "sistema", "botão de pânico acionado")
        self.panico_pendente.clear()
        for cf in self.repo.conflitos.values():
            esc = f"conflito:{cf.id}"
            if cf.status == "ABERTO":
                canc = cf.tipo == "CANCELAMENTO_COM_MOVIMENTO"
                self.alertas.avaliar("CANCELAMENTO_COM_MOVIMENTO" if canc else "CONFLITO_VINCULO", esc, True, Severidade.CRITICO,
                                     f"{cf.tipo}: {cf.descricao}", agora, cf.payload.get("viagem") if canc else None)
            else:
                self.alertas.resolver_do_escopo(esc, "conflito resolvido", agora)
        self._fontes_defasadas(agora)
        from . import motor
        motor.escalonar(self, agora)
        self.incidentes.sincronizar(self.alertas.alertas, agora)
        self.heartbeat_em = self.clock()
        self.ultima_duracao_ms = int((self.heartbeat_em - t0).total_seconds() * 1000)

    def _fontes_defasadas(self, agora: datetime) -> None:
        p = self.params
        if self.ultima_leitura_ok_em is not None:
            self.fontes_ok[self.fonte.nome] = self.ultima_leitura_ok_em
        for nome, ok_em in self.fontes_ok.items():
            idade = (agora - ok_em).total_seconds() / 60
            self.alertas.avaliar("FONTE_DEFASADA", f"fonte:{nome}", idade > p.fonte_defasada_min,
                                 Severidade.CRITICO if idade > p.fonte_defasada_critico_min else Severidade.ATENCAO,
                                 f"Fonte {nome} sem leitura há {idade:.0f} min", agora)

    def avaliar_motor(self, idade_heartbeat_s: float | None, ciclo_s: float) -> None:
        """MOTOR_PARADO: avaliado pela API (o worker morto não pode avisar que morreu) — §10.7."""
        agora = self.clock()
        parado = idade_heartbeat_s is not None and idade_heartbeat_s > self.params.motor_parado_ciclos * ciclo_s
        self.alertas.avaliar("MOTOR_PARADO", "sistema", parado, Severidade.CRITICO,
                             f"Worker sem heartbeat há {(idade_heartbeat_s or 0) / 60:.0f} min", agora)
        self.incidentes.sincronizar(self.alertas.alertas, agora)

    def reconhecer_incidente(self, incidente_id: str, autor: str) -> None:
        """Um ACK no incidente reconhece todos os alertas abertos dele naquele momento."""
        agora, inc = self.clock(), self.incidentes.incidentes[incidente_id]
        for a in self.alertas.alertas.values():
            if a.incidente_id == incidente_id and a.status == "ABERTO":
                self.alertas.reconhecer(a.id, autor, agora)
        if inc.status == "ABERTO":
            inc.status, inc.responsavel = "EM_TRATATIVA", autor

    def resolver_incidente(self, incidente_id: str, motivo: str, autor: str) -> None:
        if not motivo.strip():
            raise ValueError("motivo obrigatório")
        agora, inc = self.clock(), self.incidentes.incidentes[incidente_id]
        for a in self.alertas.alertas.values():
            if a.incidente_id == incidente_id and a.status != "RESOLVIDO":
                self.alertas.resolver(a.id, motivo, autor, agora)
        inc.status, inc.resolvido_em, inc.resolucao = "RESOLVIDO", agora, f"{autor}: {motivo}"

    def _gps(self, v: Viagem, agora: datetime) -> None:
        """Processa as posições da janela e avalia os alertas que dependem de GPS (§10.7)."""
        from .gps import processar_viagem
        p, esc = self.params, f"viagem:{v.id}"
        if v.id not in self.repo.posicoes:  # viagem aberta neste ciclo: busca a janela de posições agora
            self.repo.carregar_janela(self, v)
        processar_viagem(self, v, self.repo.posicoes.get(v.id, []), self.repo.macros.get(v.id, []), agora)
        tem_gps = v.ultima_posicao_em is not None
        if not tem_gps:
            return
        al = self.alertas.avaliar
        al("SEM_SAIDA_APOS_DOC", esc, v.fase == Fase.DOCUMENTADA and v.saida_origem_em is None
           and (agora - v.inicio_em) > timedelta(minutes=p.sem_saida_apos_doc_min), Severidade.ATENCAO,
           f"#{v.numero} {v.placa}: documentada há {(agora - v.inicio_em).total_seconds() / 3600:.1f} h e ainda no pátio",
           agora, v.id)
        sem = (agora - v.ultima_posicao_em).total_seconds() / 60
        al("SEM_SINAL", esc, sem > p.sem_sinal_min, Severidade.CRITICO if sem > p.sem_sinal_critico_min else Severidade.ATENCAO,
           f"#{v.numero} {v.placa}: sem posição há {sem:.0f} min", agora, v.id)
        pend = max((x.duracao_min(agora) for x in v.paradas if x.categoria == "PENDENTE" and x.motivo is None), default=0.0)
        al("PARADA_PENDENTE", esc, pend > p.parada_pendente_atencao_min,
           Severidade.CRITICO if pend > p.parada_pendente_critico_min else Severidade.ATENCAO,
           f"#{v.numero} {v.placa}: parada sem classificação há {pend:.0f} min", agora, v.id)
        no_dest = v.fase == Fase.NO_DESTINO and v.chegada_destino_em is not None
        h_dest = (agora - v.chegada_destino_em).total_seconds() / 3600 if no_dest else 0.0
        al("CHEGADA_DESTINO", esc, no_dest and h_dest < 0.5, Severidade.INFO,
           f"#{v.numero} {v.placa}: chegou ao destino", agora, v.id)
        al("PERMANENCIA_DESTINO", esc, no_dest and h_dest > p.permanencia_destino_h, Severidade.ATENCAO,
           f"#{v.numero} {v.placa}: no destino há {h_dest:.1f} h sem baixa", agora, v.id)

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

    def classificar_parada(self, viagem_id: str, parada_id: str, categoria: str, motivo: str, observacao: str | None,
                           autor: str) -> Viagem:
        """Classificação manual (RF-08): prevalece sobre a automática; o prazo ajustado e a cascata acompanham."""
        from ..domain.cascata import calcular_cascata
        from ..domain.paradas import aplicar_orcamento_descanso
        from .gps import reclassificar_manual
        v = self.repo.viagens[viagem_id]
        agora = self.clock()
        reclassificar_manual(v, parada_id, categoria, motivo, observacao, autor, agora)
        aplicar_orcamento_descanso(v.paradas, self.params)
        v.calculo.cascata = {k: round(x, 4) for k, x in calcular_cascata(v, agora).segmentos.items()}
        return v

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
