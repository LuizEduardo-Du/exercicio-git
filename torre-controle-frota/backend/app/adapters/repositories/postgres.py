"""Persistência em PostgreSQL: carrega o estado, deixa o domínio decidir e grava só o que mudou.

Cada unidade de trabalho roda numa transação com `pg_advisory_xact_lock` (um escritor por vez).
Mudanças visíveis ao painel vão para `outbox_evento` NA MESMA transação (o trigger dispara o NOTIFY).
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from ...domain.alertas import MotorAlertas
from ...domain.gps import Entrega, Local, Macro, Parada, Posicao
from ...domain.incidentes import Incidente
from ...domain.modelos import (
    Alerta,
    Calculo,
    Conflito,
    EventoViagem,
    Fase,
    Parametros,
    Rota,
    Severidade,
    Situacao,
    Snapshot,
    Viagem,
)
from ...services.torre import Torre
from ..sources.base import CteRegistro
from .memoria import RepoMemoria

# chave legal -> (campo de Parametros, multiplicador para converter a unidade da tabela em minutos)
PARAM_LEGAL = {"DESCANSO_INTERJORNADA_H": ("descanso_interjornada_min", 60), "JORNADA_NORMAL_H": ("jornada_normal_min", 60),
               "HORAS_EXTRAS_MAX_H": ("horas_extras_max_min", 60), "REFEICAO_MIN_H": ("refeicao_min", 60),
               "DIRECAO_CONTINUA_MAX_MIN": ("direcao_continua_max_min", 1), "PAUSA_DIRECAO_MIN": ("pausa_direcao_min", 1),
               "TEMPO_ESPERA_CONTA_JORNADA": ("tempo_espera_conta_jornada", 1)}
JANELA_HISTORICO = timedelta(days=30)
JANELA_RESOLVIDOS = timedelta(days=7)
EIXO = {"FASE": "FASE", "ABERTURA": "SISTEMA", "CTE": "DOCUMENTO", "SAIDA": "FASE", "CHEGADA": "FASE", "ENTREGA": "FASE",
        "MOVIMENTO": "MOVIMENTO", "PARADA_INICIO": "PARADA", "PARADA_FIM": "PARADA", "PARADA_CLASSIFICADA": "HUMANO"}


def _j(o: Any) -> str:
    return json.dumps(o, default=str, sort_keys=True)


def _reg_json(r: CteRegistro) -> dict:
    return json.loads(_j(asdict(r)))


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def _reg_obj(d: dict) -> CteRegistro:
    d = dict(d)
    for k in ("autorizado_em", "emissao_em", "cancelado_em"):
        d[k] = _dt(d.get(k))
    for k in ("entregas_extra", "reboques"):
        d[k] = tuple(d.get(k) or ())
    return CteRegistro(**d)


class RepoPostgres(RepoMemoria):
    def __init__(self, conn: psycopg.Connection, pers: "Persistencia | None" = None):
        super().__init__()
        self.conn, self.pers = conn, pers

    def carregar_janela(self, torre, v) -> None:
        if self.pers is not None:
            self.pers.janela_viagem(torre, v)

    def carregar_conformidade(self, v) -> None:
        if self.pers is not None:
            self.pers.conformidade_viagens([v], self)

    def novo_numero(self) -> int:
        return self.conn.execute("SELECT nextval(pg_get_serial_sequence('viagem','numero'))").fetchone()[0]


class Persistencia:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn
        self._fp_ev: dict[str, str] = {}
        self._fp_alerta: dict[str, str] = {}
        self._fp_alerta_ev: dict[str, str] = {}
        self._fp_conf: dict[str, str] = {}
        self._docs: set[str] = set()
        self._canc_ini: set[str] = set()
        self._cte_ini: dict[str, str] = {}
        self._n_eventos: dict[str, int] = {}
        self._carregado_em: datetime | None = None
        self._veiculo: dict[str, str] = {}
        self._fp_parada: dict[str, str] = {}
        self._conf_ini: dict[str, str] = {}
        self._fp_inc: dict[str, str] = {}
        self._n_trat: dict[str, int] = {}
        self._fp_entrega: dict[tuple[str, int], str] = {}

    # ------------------------------------------------------------ leitura
    def rotas(self) -> list[Rota]:
        out = []
        for id_, desc, sla, tol, hist, ol, dl, geo, v50, v20 in self.conn.execute(
                "SELECT id, descricao, sla_horas, tolerancia_horas, lead_time_historico_h, origem_local_id, destino_local_id, "
                "ST_AsGeoJSON(corredor::geometry)::json, velocidade_p50_kmh, velocidade_p20_kmh FROM rota WHERE ativo"):
            o, d = desc.split(" → ")
            cor = tuple((la, lo) for lo, la in geo["coordinates"]) if geo else ()
            out.append(Rota(str(id_), o, d, float(sla), float(tol), tuple(float(x) for x in hist),
                            str(ol) if ol else None, str(dl) if dl else None, cor,
                            float(v50) if v50 else None, float(v20) if v20 else None))
        return out

    def locais(self) -> list[Local]:
        return [Local(str(i), n, tp, la, lo, r or 500, bool(a)) for i, n, tp, la, lo, r, a in self.conn.execute(
            "SELECT id, nome, tipo, ST_Y(geom::geometry), ST_X(geom::geometry), raio_m, autorizado_produto_perigoso "
            "FROM local WHERE ativo ORDER BY nome")]

    def parametros(self) -> Parametros:
        """Regras numéricas vêm da tabela `parametro` (versionada por vigência) — nunca fixas no código."""
        p = Parametros()
        rows = self.conn.execute("SELECT chave, valor, id FROM parametro WHERE vigente_desde <= now() AND "
                                 "(vigente_ate IS NULL OR vigente_ate > now())").fetchall()
        for chave, valor, _ in rows:
            campo, mult = PARAM_LEGAL.get(chave, (chave.lower(), 1))
            if hasattr(p, campo) and valor is not None:
                atual = getattr(p, campo)
                setattr(p, campo, type(atual)(valor * mult) if isinstance(atual, (int, float)) and not isinstance(atual, bool)
                        else valor)
        p.versao_regras = "p" + str(max((r[2] for r in rows), default=0))
        return p

    def parametros_legais_nao_validados(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT chave FROM parametro WHERE requer_validacao_juridica AND validado_por IS NULL AND valor <> 'null'::jsonb AND "
            "vigente_desde <= now() AND (vigente_ate IS NULL OR vigente_ate > now()) ORDER BY chave")]

    def montar(self, fonte, clock, params=None) -> Torre:
        t = Torre(fonte, self.rotas(), clock, params or self.parametros(), self.locais())
        t.cadeias = {r[0]: [x["para"] for x in r[1]] for r in self.conn.execute(
            "SELECT DISTINCT ON (codigo) codigo, escalonamento FROM regra_alerta WHERE ativa ORDER BY codigo, versao DESC")
            if r[1]}
        t.plantao_aberto = bool(self.conn.execute("SELECT 1 FROM plantao WHERE fim_em IS NULL LIMIT 1").fetchone())
        t.fontes_ok = {r[0]: r[1] for r in self.conn.execute(
            "SELECT fonte, max(finalizado_em) FROM execucao_ingestao WHERE status='OK' AND finalizado_em > now() - interval '7 days' "
            "GROUP BY fonte")}
        t.repo = RepoPostgres(self.conn, self)
        t.alertas = MotorAlertas(t.params.ciclos_confirmacao)
        self._carregar(t, clock())
        return t

    def _carregar(self, t: Torre, agora: datetime) -> None:
        c, repo = self.conn, t.repo
        self._carregado_em = agora
        corte = agora - JANELA_HISTORICO
        for row in c.execute("""SELECT v.id, v.numero, v.rota_id, ve.placa, coalesce(m.nome,'—'), v.fase, v.situacao,
                v.inicio_em, v.chegada_em, v.chegada_fonte, v.parametros_snapshot, v.version,
                k.pct_sla_consumido, k.eta_p50_em, k.eta_p80_em, k.calculado_em, k.jornada_estado,
                v.movimento::text, v.saida_origem_em, v.chegada_destino_geocerca_em, v.cliente, k.ultima_posicao_em,
                k.km_restantes, k.gps_estado, v.veiculo_tracao_id, k.dados_defasados,
                k.eta_modo, k.degrau_previsto, v.numero_onu, v.classe_risco, v.produto
              FROM viagem v JOIN veiculo ve ON ve.id = v.veiculo_tracao_id
              LEFT JOIN motorista m ON m.id = v.motorista_id
              LEFT JOIN viagem_calculo k ON k.viagem_id = v.id
              WHERE v.fase NOT IN ('ENTREGUE','CANCELADA') OR v.inicio_em >= %s ORDER BY v.numero""", (corte,)):
            (id_, num, rota, placa, mot, fase, sit, ini, cheg, cfonte, snap, ver, pct, p50, p80, calc_em, jor,
             mov, saida, cheg_dest, cliente, ult_pos, km_rest, gps, vei_id, defasado, eta_modo, degrau, onu, classe, prod) = row
            s = Snapshot(**snap)
            v = Viagem(str(id_), num, str(rota), placa, mot, [], ini, s, Fase(fase), cheg, cfonte, version=ver)
            pct = float(pct or 0)
            v.calculo = Calculo(pct, pct * s.sla_horas / 100, p50, p80, "SO_TEMPO", Situacao(sit),
                                (jor or {}).get("histerese_ciclos_ok", 0), calc_em)
            v.movimento, v.saida_origem_em, v.chegada_destino_em, v.cliente = mov, saida, cheg_dest, cliente
            v.ultima_posicao_em, v.km_restantes = ult_pos, float(km_rest) if km_rest is not None else None
            gps = gps or {}
            v.numero_onu, v.classe_risco, v.produto = (onu.strip() if onu else None), classe, prod
            v.calculo.modo_eta, v.calculo.degrau_previsto = eta_modo or "SO_TEMPO", bool(degrau)
            v.calculo.jornada = dict((jor or {}).get("jornada", {}))
            v.emergencia_macro_em = _dt(gps.get("emergencia_macro_em"))
            v.gps_ancora_em = _dt(gps.get("ancora_em"))
            v.ultima_lat, v.ultima_lon, v.km_percorridos = gps.get("lat"), gps.get("lon"), gps.get("km_percorridos")
            v.calculo.cascata, v.calculo.dados_defasados = dict(gps.get("cascata", {})), bool(defasado)
            self._veiculo[v.id] = str(vei_id)
            repo.viagens[v.id] = v
        for vid, chave in c.execute("""SELECT viagem_id, chave_acesso FROM documento_viagem WHERE viagem_id IS NOT NULL
                                       ORDER BY autorizado_em NULLS LAST, emitido_em, created_at"""):
            vid, chave = str(vid), chave.strip()
            if vid in repo.viagens:
                repo.viagens[vid].cte_ccod if False else repo.viagens[vid].cte_chaves.append(chave)
            repo.cte_para_viagem[chave] = vid
        for chave, sit in c.execute("SELECT chave_acesso, situacao FROM documento_viagem"):
            chave = chave.strip()
            self._docs.add(chave)
            repo.cte_vistos.add(chave)
            if sit == "CANCELADO":
                repo.cte_cancelamento_aplicado.add(chave)
        self._canc_ini = set(repo.cte_cancelamento_aplicado)
        self._cte_ini = dict(repo.cte_para_viagem)
        for vid, em, tipo, det, autor in c.execute(
                "SELECT viagem_id, ocorrido_em, tipo, payload->>'detalhe', autor FROM evento_viagem "
                "WHERE viagem_id = ANY(%s::uuid[]) ORDER BY id", (list(repo.viagens),)):
            v = repo.viagens.get(str(vid))
            if v is not None:
                v.eventos.append(EventoViagem(em, tipo, det or "", autor))
        for v in repo.viagens.values():
            self._n_eventos[v.id] = len(v.eventos)
        ids = list(repo.viagens)
        for row in c.execute("""SELECT p.id, p.viagem_id, p.inicio_em, p.fim_em, ST_Y(p.geom::geometry), ST_X(p.geom::geometry),
                p.categoria, p.motivo, p.local_id, p.causa_parada_id, p.classificado_por, p.classificado_em, p.observacao,
                (SELECT login FROM usuario WHERE id = p.classificado_por_usuario)
              FROM parada p WHERE p.viagem_id = ANY(%s::uuid[]) ORDER BY p.inicio_em""", (ids,)):
            (pid, vid, ini, fim, la, lo, cat, mot, loc, causa, por, por_em, obs, autor) = row
            par = Parada(str(pid), ini, fim, la or 0.0, lo or 0.0, cat, mot, str(loc) if loc else None,
                         str(causa) if causa else None, por, autor, por_em, obs)
            repo.viagens[str(vid)].paradas.append(par)
            self._fp_parada[par.id] = self._fp_par(par)
        for vid, seq, nome, loc, cli, cheg, fimd, st in c.execute(
                """SELECT e.viagem_id, e.sequencia, coalesce(l.nome, e.cliente, ''), e.destino_local_id, e.cliente,
                          e.chegada_em, e.fim_descarga_em, e.status
                   FROM entrega e LEFT JOIN local l ON l.id = e.destino_local_id
                   WHERE e.viagem_id = ANY(%s::uuid[]) ORDER BY e.sequencia""", (ids,)):
            ent = Entrega(seq, nome, str(loc) if loc else None, cli, cheg, fimd, st)
            repo.viagens[str(vid)].entregas.append(ent)
            self._fp_entrega[(str(vid), seq)] = self._fp_ent(ent)
        for vid, placa in c.execute("""SELECT vc.viagem_id, ve.placa FROM viagem_composicao vc JOIN veiculo ve ON ve.id = vc.veiculo_id
                                       WHERE vc.viagem_id = ANY(%s::uuid[]) AND vc.posicao > 0 ORDER BY vc.posicao""", (ids,)):
            repo.viagens[str(vid)].reboques.append(placa)
        self._carregar_posicoes(t)
        self._carregar_conformidade(t)
        for row in c.execute("""SELECT id, tipo, detalhe, status, resolucao, resolvido_em, created_at,
                (SELECT login FROM usuario WHERE id = resolvido_por) FROM conflito
                WHERE status = 'ABERTO' OR resolvido_em >= %s""", (agora - JANELA_RESOLVIDOS,)):
            id_, tipo, det, st, res, res_em, criado, res_por = row
            payload = dict(det["payload"])
            payload["registro"] = _reg_obj(payload["registro"])
            cf = Conflito(str(id_), tipo, det["chave_cte"], det["descricao"], criado, payload, st, res_em, res, res_por)
            repo.conflitos[cf.id] = cf
            self._fp_conf[cf.id] = self._fp_conflito(cf)
        for row in c.execute("""SELECT i.id, i.viagem_id, i.tipo, i.severidade_max, i.aberto_em, i.status,
                (SELECT login FROM usuario WHERE id = i.responsavel_id), i.resolvido_em FROM incidente i
                WHERE i.status <> 'RESOLVIDO' OR i.resolvido_em >= %s""", (agora - JANELA_RESOLVIDOS,)):
            inc = Incidente(str(row[0]), str(row[1]) if row[1] else None, row[2], Severidade(row[3]), row[4], row[5], row[6], row[7])
            t.incidentes.incidentes[inc.id] = inc
            self._fp_inc[inc.id] = self._fp_incidente(inc)
        for row in c.execute("""SELECT id, viagem_id, escopo, regra, severidade, mensagem, contexto, status, condicao_ativa,
                aberto_em, reconhecido_em, resolvido_em, ultima_avaliacao_em, incidente_id, nivel_escalonamento, adiado_ate,
                adiado_motivo FROM alerta
                WHERE status <> 'RESOLVIDO' OR resolvido_em >= %s""", (agora - JANELA_RESOLVIDOS,)):
            id_, vid, esc, regra, sev, msg, ctx, st, ativa, aberto, rec_em, res_em, aval, inc_id, nivel, adi_ate, adi_mot = row
            a = Alerta(str(id_), regra, esc, Severidade(sev), msg, aberto, str(vid) if vid else None, st, ativa,
                       ctx.get("ciclos_falsos", 0), aval, ctx.get("reconhecido_por"), rec_em, res_em,
                       ctx.get("resolucao"), list(ctx.get("historico", [])), str(inc_id) if inc_id else None, nivel or 0,
                       adi_ate, adi_mot, dict(ctx.get("contexto", {})), list(ctx.get("tratativas", [])))
            t.alertas.alertas[a.id] = a
            self._fp_alerta[a.id] = _j(asdict(a))
            self._fp_alerta_ev[a.id] = self._fp_alerta_evento(a)
            self._n_trat[a.id] = len(a.tratativas)
        for v in repo.viagens.values():
            self._fp_ev[v.id] = self._fp_viagem(v)  # só depois de carregar CT-es, eventos, paradas e entregas

    def conformidade_viagens(self, viagens: list[Viagem], repo) -> None:
        """Validades de MOPP (motorista) e CIV/CIPP/CRLV (tração + reboques). Placa/motorista ausente no cadastro ⇒ SEM_DADO."""
        placas = {x for v in viagens for x in [v.placa, *v.reboques]}
        nomes = {v.motorista for v in viagens}
        ve = {r[0]: r[1:] for r in self.conn.execute(
            "SELECT placa, civ_validade, cipp_validade, crlv_validade FROM veiculo WHERE placa = ANY(%s)", (list(placas),))}
        mo = {r[0]: r[1] for r in self.conn.execute(
            "SELECT nome, mopp_validade FROM motorista WHERE nome = ANY(%s)", (list(nomes),))}
        for v in viagens:
            itens = [("MOPP", v.motorista, mo.get(v.motorista))]
            for placa in [v.placa, *v.reboques]:
                civ, cipp, crlv = ve.get(placa, (None, None, None))
                itens += [("CIV", placa, civ), ("CIPP", placa, cipp), ("CRLV", placa, crlv)]
            repo.conformidade_dados[v.id] = itens

    def _carregar_conformidade(self, t: Torre) -> None:
        self.conformidade_viagens([v for v in t.repo.viagens.values() if v.ativa], t.repo)
        self._conf_ini = {r[0]: r[1] for r in self.conn.execute(
            """SELECT viagem_id::text, string_agg(item||'|'||referencia||'|'||status, ',' ORDER BY item, referencia)
               FROM conformidade_checagem c WHERE checado_em = (SELECT max(checado_em) FROM conformidade_checagem
                                                                 WHERE viagem_id = c.viagem_id) GROUP BY viagem_id""")}

    def _carregar_posicoes(self, t: Torre) -> None:
        for v in t.repo.viagens.values():
            if v.ativa:
                self.janela_viagem(t, v)

    def janela_viagem(self, t: Torre, v: Viagem) -> None:
        """Janela de posições da viagem: desde a âncora (fim da última parada fechada). Se chegou posição ANTIGA desde o
        último ciclo (recebido_em > calculado_em), recua a âncora para o início da parada afetada (reprocessa)."""
        c, repo, p = self.conn, t.repo, t.params
        vei = self._veiculo.get(v.id)
        if vei is None:  # viagem aberta neste mesmo ciclo
            r = c.execute("SELECT id FROM veiculo WHERE placa = %s", (v.placa,)).fetchone()
            if r is None:
                repo.posicoes[v.id], repo.macros[v.id] = [], []
                return
            vei = self._veiculo[v.id] = str(r[0])
        pre = v.inicio_em - timedelta(hours=p.janela_pre_cte_h)
        if v.gps_ancora_em and v.calculo.calculado_em:
            tardia = c.execute("SELECT min(registrado_em) FROM posicao WHERE veiculo_id=%s AND recebido_em > %s AND registrado_em < %s",
                               (vei, v.calculo.calculado_em, v.gps_ancora_em)).fetchone()[0]
            if tardia is not None:
                ini = [x.inicio_em for x in v.paradas if x.inicio_em <= tardia]
                v.gps_ancora_em = max(ini) if ini else pre
        desde = v.gps_ancora_em or pre
        repo.posicoes[v.id] = [Posicao(r[0], r[1], r[2], float(r[3] or 0), r[4]) for r in c.execute(
            "SELECT registrado_em, ST_Y(geom::geometry), ST_X(geom::geometry), velocidade_kmh, ignicao FROM posicao "
            "WHERE veiculo_id = %s AND registrado_em >= %s AND geom IS NOT NULL ORDER BY registrado_em LIMIT 50000", (vei, desde))]
        repo.macros[v.id] = [Macro(r[0], r[1]) for r in c.execute(
            "SELECT registrado_em, codigo FROM macro_rastreador WHERE veiculo_id=%s AND registrado_em >= %s", (vei, desde))]

    @staticmethod
    def _fp_par(x: Parada) -> str:
        return _j([x.inicio_em, x.fim_em, x.categoria, x.motivo, x.causa_parada_id, x.classificado_por, x.observacao, x.local_id])

    @staticmethod
    def _fp_ent(e: Entrega) -> str:
        return _j([e.status, e.chegada_em, e.fim_descarga_em])

    # ------------------------------------------------------------ fingerprints
    @staticmethod
    def _fp_viagem(v: Viagem) -> str:
        return _j([v.fase.value, v.calculo.situacao.value, v.version, len(v.cte_chaves), v.chegada_em,
                   v.chegada_fonte, v.placa, v.motorista, v.movimento, v.saida_origem_em, v.chegada_destino_em,
                   v.prazo_ajustado_em])

    @staticmethod
    def _fp_alerta_evento(a: Alerta) -> str:
        return _j([a.status, a.severidade.value, a.condicao_ativa, a.reconhecido_por, a.nivel_escalonamento, a.incidente_id,
                   a.adiado_ate])

    @staticmethod
    def _fp_incidente(i: Incidente) -> str:
        return _j([i.status, i.severidade_max.value, i.responsavel, i.resolvido_em])

    @staticmethod
    def _fp_conflito(c: Conflito) -> str:
        return _j([c.status, c.resolucao, c.resolvido_em])

    # ------------------------------------------------------------ escrita
    def _outbox(self, tipo: str, payload: dict) -> None:
        self.conn.execute("INSERT INTO outbox_evento (tipo, payload) VALUES (%s, %s)", (tipo, Jsonb(payload)))

    def _id_veiculo(self, placa: str, papel: str = "TRACAO") -> str:
        return str(self.conn.execute(
            "INSERT INTO veiculo (placa, papel) VALUES (%s, %s) ON CONFLICT (placa) DO UPDATE SET placa = EXCLUDED.placa "
            "RETURNING id", (placa, papel)).fetchone()[0])

    def _id_motorista(self, nome: str) -> str | None:
        if nome in ("", "—"):
            return None
        r = self.conn.execute("SELECT id FROM motorista WHERE nome = %s LIMIT 1", (nome,)).fetchone()
        if r:
            return str(r[0])
        return str(self.conn.execute("INSERT INTO motorista (nome) VALUES (%s) RETURNING id", (nome,)).fetchone()[0])

    def persistir(self, t: Torre) -> None:
        c, repo, agora = self.conn, t.repo, t.clock()
        # 1. viagens (+ cálculo) -- primeiro as que mudaram de verdade; o cálculo grava sempre (ativas)
        for v in repo.viagens.values():
            fp = self._fp_viagem(v)
            novo = v.id not in self._fp_ev
            if novo or fp != self._fp_ev[v.id]:
                snap = asdict(v.snapshot)
                c.execute("""INSERT INTO viagem (id, numero, fase, situacao, veiculo_tracao_id, motorista_id, rota_id, inicio_em,
                        chegada_em, chegada_fonte, baixa_registrada_em, entregue_em, prazo_contratual_em, prazo_ajustado_em,
                        parametros_snapshot, version, movimento, saida_origem_em, chegada_destino_geocerca_em, cliente,
                        numero_onu, classe_risco, produto)
                      VALUES (%(id)s,%(num)s,%(fase)s,%(sit)s,%(vei)s,%(mot)s,%(rota)s,%(ini)s,%(cheg)s,%(cf)s,%(baixa)s,%(ent)s,
                        %(pc)s,%(pa)s,%(snap)s,%(ver)s,%(mov)s::estado_movimento,%(saida)s,%(cd)s,%(cli)s,%(onu)s,%(cr)s,%(prod)s)
                      ON CONFLICT (id) DO UPDATE SET fase=EXCLUDED.fase, situacao=EXCLUDED.situacao, chegada_em=EXCLUDED.chegada_em,
                        chegada_fonte=EXCLUDED.chegada_fonte, baixa_registrada_em=EXCLUDED.baixa_registrada_em,
                        entregue_em=EXCLUDED.entregue_em, version=EXCLUDED.version, prazo_ajustado_em=EXCLUDED.prazo_ajustado_em,
                        movimento=EXCLUDED.movimento, saida_origem_em=EXCLUDED.saida_origem_em,
                        chegada_destino_geocerca_em=EXCLUDED.chegada_destino_geocerca_em""",
                          dict(id=v.id, num=v.numero, fase=v.fase.value, sit=v.calculo.situacao.value,
                               vei=self._id_veiculo(v.placa), mot=self._id_motorista(v.motorista), rota=v.rota_id,
                               ini=v.inicio_em, cheg=v.chegada_em, cf=v.chegada_fonte,
                               baixa=v.chegada_em if v.chegada_fonte == "BAIXA_MANUAL" else None,
                               ent=v.chegada_em if v.fase == Fase.ENTREGUE else None, pc=v.prazo_contratual_em,
                               pa=v.prazo_ajustado_em, snap=Jsonb(snap), ver=v.version, mov=v.movimento,
                               saida=v.saida_origem_em, cd=v.chegada_destino_em, cli=v.cliente, onu=v.numero_onu, cr=v.classe_risco,
                               prod=v.produto))
                if novo:  # composição veicular: 0 = tração, 1..3 = reboques
                    c.execute("INSERT INTO viagem_composicao (viagem_id, posicao, veiculo_id) VALUES (%s,0,%s) ON CONFLICT DO NOTHING",
                              (v.id, self._id_veiculo(v.placa)))
                    for i, rb in enumerate(v.reboques[:3], 1):
                        c.execute("INSERT INTO viagem_composicao (viagem_id, posicao, veiculo_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                                  (v.id, i, self._id_veiculo(rb, "REBOQUE")))
                self._outbox("viagem.atualizada", {"viagem_id": v.id, "numero": v.numero, "fase": v.fase.value,
                                                   "situacao": v.calculo.situacao.value})
                self._fp_ev[v.id] = fp
            k = v.calculo
            if v.ativa or novo or k.calculado_em:
                cs = k.cascata
                gps = {"ancora_em": v.gps_ancora_em, "lat": v.ultima_lat, "lon": v.ultima_lon,
                       "km_percorridos": v.km_percorridos, "cascata": cs, "emergencia_macro_em": v.emergencia_macro_em}
                c.execute("""INSERT INTO viagem_calculo (viagem_id, calculado_em, motor_versao, eta_modo, eta_p50_em, eta_p80_em,
                        pct_sla_consumido, jornada_estado, ultima_posicao_em, dados_defasados, km_restantes, gps_estado,
                        degrau_previsto, h_patio_origem, h_direcao, h_orcada, h_extraordinaria_justificada, h_nao_justificada, h_pendente, h_destino)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (viagem_id) DO UPDATE SET calculado_em=EXCLUDED.calculado_em, eta_p50_em=EXCLUDED.eta_p50_em,
                        eta_p80_em=EXCLUDED.eta_p80_em, pct_sla_consumido=EXCLUDED.pct_sla_consumido,
                        jornada_estado=EXCLUDED.jornada_estado, ultima_posicao_em=EXCLUDED.ultima_posicao_em,
                        eta_modo=EXCLUDED.eta_modo, degrau_previsto=EXCLUDED.degrau_previsto,
                        dados_defasados=EXCLUDED.dados_defasados, km_restantes=EXCLUDED.km_restantes, gps_estado=EXCLUDED.gps_estado,
                        h_patio_origem=EXCLUDED.h_patio_origem, h_direcao=EXCLUDED.h_direcao, h_orcada=EXCLUDED.h_orcada,
                        h_extraordinaria_justificada=EXCLUDED.h_extraordinaria_justificada,
                        h_nao_justificada=EXCLUDED.h_nao_justificada, h_pendente=EXCLUDED.h_pendente, h_destino=EXCLUDED.h_destino""",
                          (v.id, k.calculado_em or agora, v.snapshot.versao_regras,
                           "SIMULACAO_GPS" if k.modo_eta in ("SIMULACAO_GPS", "CHEGOU") else "SO_TEMPO", k.eta_p50, k.eta_p80,
                           round(k.pct_sla, 1), Jsonb({"histerese_ciclos_ok": k.ciclos_ok, "jornada": k.jornada}, dumps=_j),
                           v.ultima_posicao_em, k.dados_defasados, v.km_restantes, Jsonb(gps, dumps=_j), k.degrau_previsto,
                           cs.get("PATIO_ORIGEM"), cs.get("DIRECAO"), cs.get("ORCADO"), cs.get("EXTRAORDINARIO"),
                           cs.get("NAO_JUSTIFICADO"), cs.get("PENDENTE"),
                           (cs.get("FILA_DESTINO", 0) + cs.get("DESCARGA", 0)) if cs else None))
                c.execute("UPDATE viagem SET situacao = %s WHERE id = %s AND situacao <> %s",
                          (k.situacao.value, v.id, k.situacao.value))
        # 2. documentos
        for chave, r in repo.registros_vistos.items():
            if chave not in self._docs:
                c.execute("""INSERT INTO documento_viagem (viagem_id, tipo, subtipo, chave_acesso, numero, emitido_em,
                        autorizado_em, situacao, cancelado_em, chave_substituida, fonte)
                      VALUES (%s,'CTE',%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (chave_acesso) DO NOTHING""",
                          (repo.cte_para_viagem.get(chave), r.tipo, chave, chave, r.emissao_em, r.autorizado_em,
                           "CANCELADO" if chave in repo.cte_cancelamento_aplicado else "AUTORIZADO", r.cancelado_em,
                           r.referencia if r.tipo == "SUBSTITUTO" else None, t.fonte.nome))
                self._docs.add(chave)
            elif chave in repo.cte_cancelamento_aplicado and chave not in self._canc_ini:
                c.execute("UPDATE documento_viagem SET situacao='CANCELADO', cancelado_em=%s WHERE chave_acesso=%s",
                          (r.cancelado_em, chave))
                self._canc_ini.add(chave)
        for chave, vid in repo.cte_para_viagem.items():
            if self._cte_ini.get(chave) != vid:
                c.execute("UPDATE documento_viagem SET viagem_id = %s WHERE chave_acesso = %s", (vid, chave))
                self._cte_ini[chave] = vid
        # 3. eventos da viagem (append-only)
        for v in repo.viagens.values():
            for e in v.eventos[self._n_eventos.get(v.id, 0):]:
                c.execute("""INSERT INTO evento_viagem (viagem_id, eixo, tipo, ocorrido_em, payload, autor)
                      VALUES (%s,%s,%s,%s,%s,%s)""", (v.id, EIXO.get(e.tipo, "SISTEMA"), e.tipo, e.em,
                                                       Jsonb({"detalhe": e.detalhe}), e.autor))
            self._n_eventos[v.id] = len(v.eventos)
        # 3b. paradas, entregas (precisam existir antes de alertas/consultas)
        if repo.paradas_removidas:
            c.execute("UPDATE parada SET causa_parada_id = NULL WHERE causa_parada_id = ANY(%s::uuid[])", (repo.paradas_removidas,))
            c.execute("DELETE FROM parada WHERE id = ANY(%s::uuid[])", (repo.paradas_removidas,))
            for pid in repo.paradas_removidas:
                self._fp_parada.pop(pid, None)
            repo.paradas_removidas.clear()
        for v in repo.viagens.values():
            for par in sorted(v.paradas, key=lambda x: x.inicio_em):
                fp = self._fp_par(par)
                if self._fp_parada.get(par.id) == fp:
                    continue
                c.execute("""INSERT INTO parada (id, viagem_id, inicio_em, fim_em, geom, local_id, categoria, motivo, causa_parada_id,
                        classificado_por, classificado_por_usuario, classificado_em, observacao)
                      VALUES (%s,%s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s,%s,%s,%s,%s,
                        (SELECT id FROM usuario WHERE login=%s),%s,%s)
                      ON CONFLICT (id) DO UPDATE SET inicio_em=EXCLUDED.inicio_em, fim_em=EXCLUDED.fim_em, geom=EXCLUDED.geom,
                        local_id=EXCLUDED.local_id, categoria=EXCLUDED.categoria, motivo=EXCLUDED.motivo,
                        causa_parada_id=EXCLUDED.causa_parada_id, classificado_por=EXCLUDED.classificado_por,
                        classificado_por_usuario=EXCLUDED.classificado_por_usuario, classificado_em=EXCLUDED.classificado_em,
                        observacao=EXCLUDED.observacao""",
                          (par.id, v.id, par.inicio_em, par.fim_em, par.lon, par.lat, par.local_id, par.categoria, par.motivo,
                           par.causa_parada_id, par.classificado_por, par.classificado_autor, par.classificado_em, par.observacao))
                self._outbox("parada.atualizada", {"viagem_id": v.id, "parada_id": par.id, "categoria": par.categoria,
                                                   "motivo": par.motivo})
                self._fp_parada[par.id] = fp
            for e in v.entregas:
                fp = self._fp_ent(e)
                if self._fp_entrega.get((v.id, e.sequencia)) == fp:
                    continue
                c.execute("""INSERT INTO entrega (viagem_id, sequencia, cliente, destino_local_id, chegada_em, fim_descarga_em, status)
                      VALUES (%s,%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (viagem_id, sequencia) DO UPDATE SET chegada_em=EXCLUDED.chegada_em,
                        fim_descarga_em=EXCLUDED.fim_descarga_em, status=EXCLUDED.status""",
                          (v.id, e.sequencia, e.cliente, e.local_id, e.chegada_em, e.fim_descarga_em, e.status))
                self._fp_entrega[(v.id, e.sequencia)] = fp
        # 4. conflitos
        for cf in repo.conflitos.values():
            fp = self._fp_conflito(cf)
            if cf.id in self._fp_conf and self._fp_conf[cf.id] == fp:
                continue
            novo = cf.id not in self._fp_conf
            pl = {k: (_reg_json(x) if isinstance(x, CteRegistro) else x) for k, x in cf.payload.items()}
            c.execute("""INSERT INTO conflito (id, tipo, documento_id, viagem_id, detalhe, status, resolucao, resolvido_por,
                    resolvido_em, created_at)
                  VALUES (%s,%s,(SELECT id FROM documento_viagem WHERE chave_acesso=%s),NULL,%s,%s,%s,
                    (SELECT id FROM usuario WHERE login=%s),%s,%s)
                  ON CONFLICT (id) DO UPDATE SET status=EXCLUDED.status, resolucao=EXCLUDED.resolucao,
                    resolvido_por=EXCLUDED.resolvido_por, resolvido_em=EXCLUDED.resolvido_em""",
                      (cf.id, cf.tipo, cf.chave_cte, Jsonb({"chave_cte": cf.chave_cte, "descricao": cf.descricao,
                                                            "payload": pl}), cf.status, cf.resolucao, cf.resolvido_por,
                       cf.resolvido_em, cf.criado_em))
            self._outbox("conflito.criado" if novo else "conflito.resolvido",
                         {"conflito_id": cf.id, "tipo": cf.tipo, "status": cf.status})
            self._fp_conf[cf.id] = fp
        # 4b. conformidade pré-viagem: grava a checagem quando o conjunto de status muda
        for v in repo.viagens.values():
            if not v.conformidade:
                continue
            assinatura = ",".join(f"{i.item}|{i.referencia}|{i.status}" for i in sorted(v.conformidade, key=lambda i: (i.item, i.referencia)))
            if self._conf_ini.get(v.id) != assinatura:
                for i in v.conformidade:
                    c.execute("INSERT INTO conformidade_checagem (viagem_id, item, referencia, validade, status, checado_em) "
                              "VALUES (%s,%s,%s,%s,%s,%s)", (v.id, i.item, i.referencia, i.validade, i.status, agora))
                self._conf_ini[v.id] = assinatura
        # 4c. incidentes
        for inc in t.incidentes.incidentes.values():
            fp = self._fp_incidente(inc)
            if self._fp_inc.get(inc.id) == fp:
                continue
            novo = inc.id not in self._fp_inc
            c.execute("""INSERT INTO incidente (id, viagem_id, tipo, status, severidade_max, responsavel_id, aberto_em, resolvido_em)
                  VALUES (%s,%s,%s,%s,%s,(SELECT id FROM usuario WHERE login=%s),%s,%s)
                  ON CONFLICT (id) DO UPDATE SET status=EXCLUDED.status, severidade_max=EXCLUDED.severidade_max,
                    responsavel_id=EXCLUDED.responsavel_id, resolvido_em=EXCLUDED.resolvido_em""",
                      (inc.id, inc.viagem_id, inc.tipo, inc.status, inc.severidade_max.value, inc.responsavel, inc.aberto_em,
                       inc.resolvido_em))
            self._outbox("incidente.criado" if novo else "incidente.atualizado",
                         {"incidente_id": inc.id, "viagem_id": inc.viagem_id, "tipo": inc.tipo, "status": inc.status,
                          "severidade": inc.severidade_max.value})
            self._fp_inc[inc.id] = fp
        # 5. alertas
        for a in t.alertas.alertas.values():
            fp = _j(asdict(a))
            if self._fp_alerta.get(a.id) == fp:
                continue
            novo = a.id not in self._fp_alerta
            relevante = novo or self._fp_alerta_ev.get(a.id) != self._fp_alerta_evento(a)
            ctx = {"historico": a.historico, "reconhecido_por": a.reconhecido_por, "resolucao": a.resolucao,
                   "ciclos_falsos": a.ciclos_falsos, "contexto": a.contexto, "tratativas": a.tratativas}
            c.execute("""INSERT INTO alerta (id, viagem_id, escopo, regra, regra_versao, severidade, mensagem, contexto, status,
                    condicao_ativa, aberto_em, reconhecido_em, resolvido_em, ultima_avaliacao_em, incidente_id,
                    nivel_escalonamento, adiado_ate, adiado_motivo)
                  VALUES (%s,%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                  ON CONFLICT (id) DO UPDATE SET severidade=EXCLUDED.severidade, mensagem=EXCLUDED.mensagem,
                    contexto=EXCLUDED.contexto, status=EXCLUDED.status, condicao_ativa=EXCLUDED.condicao_ativa,
                    reconhecido_em=EXCLUDED.reconhecido_em, resolvido_em=EXCLUDED.resolvido_em,
                    ultima_avaliacao_em=EXCLUDED.ultima_avaliacao_em, incidente_id=EXCLUDED.incidente_id,
                    nivel_escalonamento=EXCLUDED.nivel_escalonamento, adiado_ate=EXCLUDED.adiado_ate,
                    adiado_motivo=EXCLUDED.adiado_motivo""",
                      (a.id, a.viagem_id, a.escopo, a.regra, a.severidade.value, a.mensagem, Jsonb(ctx, dumps=_j), a.status,
                       a.condicao_ativa, a.aberto_em, a.reconhecido_em, a.resolvido_em, a.ultima_avaliacao_em, a.incidente_id,
                       a.nivel_escalonamento, a.adiado_ate, a.adiado_motivo))
            for tr in a.tratativas[self._n_trat.get(a.id, 0):]:
                c.execute("INSERT INTO tratativa_alerta (alerta_id, usuario_id, acao, resultado, descricao) "
                          "VALUES (%s,(SELECT id FROM usuario WHERE login=%s),%s,%s,%s)",
                          (a.id, tr["usuario"], tr["acao"], tr["resultado"], tr["descricao"]))
            self._n_trat[a.id] = len(a.tratativas)
            if relevante:  # ultima_avaliacao_em/mensagem mudam todo ciclo e não geram evento para o painel
                tipo_ev = {"FONTE_DEFASADA": "sistema.fonte_defasada", "MOTOR_PARADO": "sistema.motor_parado"}.get(
                    a.regra, "alerta.criado" if novo else "alerta.atualizado")
                self._outbox(tipo_ev, {"alerta_id": a.id, "regra": a.regra, "severidade": a.severidade.value, "status": a.status,
                                       "nivel_escalonamento": a.nivel_escalonamento, "viagem_id": a.viagem_id})
            self._fp_alerta[a.id] = fp
            self._fp_alerta_ev[a.id] = self._fp_alerta_evento(a)
        # 6. execução da ingestão
        if t.ultima_ingestao is not None:
            i = t.ultima_ingestao
            c.execute("""INSERT INTO execucao_ingestao (fonte, iniciado_em, finalizado_em, status, lidos, erro)
                  VALUES (%s,%s,%s,%s,%s,%s)""", (t.fonte.nome, agora, agora, "ERRO" if i["erro"] else "OK",
                                                  i["lidos"], i["erro"]))

    # ------------------------------------------------------------ auditoria e estado
    def auditar(self, usuario_id: str | None, acao: str, entidade: str | None = None, entidade_id: str | None = None,
                antes: Any = None, depois: Any = None, ip: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO auditoria (usuario_id, acao, entidade, entidade_id, antes, depois, ip, hash) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,'') ",
            (usuario_id, acao, entidade, entidade_id, Jsonb(antes) if antes is not None else None,
             Jsonb(depois) if depois is not None else None, ip))

    def estado_motor(self) -> dict:
        r = self.conn.execute("""SELECT instancia, finalizado_em, duracao_ms, status, now() FROM worker_heartbeat
              WHERE ciclo = 'CALCULO' AND finalizado_em IS NOT NULL ORDER BY id DESC LIMIT 1""").fetchone()
        if not r:
            return {"heartbeat_em": None, "idade_s": None, "duracao_ms": None, "status": None}
        return {"instancia": r[0], "heartbeat_em": r[1], "idade_s": (r[4] - r[1]).total_seconds(),
                "duracao_ms": r[2], "status": r[3]}

    def estado_fonte(self, prefixo: str = "ttl") -> dict:
        like = prefixo + "%"
        r = self.conn.execute("SELECT fonte, finalizado_em, status, erro FROM execucao_ingestao WHERE fonte LIKE %s "
                              "ORDER BY id DESC LIMIT 1", (like,)).fetchone()
        ok = self.conn.execute("SELECT max(finalizado_em) FROM execucao_ingestao WHERE status='OK' AND fonte LIKE %s",
                               (like,)).fetchone()[0]
        if not r:
            return {"nome": None, "ultima_leitura_ok_em": None, "erro": None}
        return {"nome": r[0], "ultima_leitura_ok_em": ok, "erro": r[3] if r[2] == "ERRO" else None}
