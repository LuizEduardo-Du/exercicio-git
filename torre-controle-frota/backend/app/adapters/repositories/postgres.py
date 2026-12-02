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
from ...domain.modelos import Alerta, Calculo, Conflito, EventoViagem, Fase, Rota, Severidade, Situacao, Snapshot, Viagem
from ...services.torre import Torre
from ..sources.base import CteRegistro
from .memoria import RepoMemoria

JANELA_HISTORICO = timedelta(days=30)
JANELA_RESOLVIDOS = timedelta(days=7)
EIXO = {"FASE": "FASE", "ABERTURA": "SISTEMA", "CTE": "DOCUMENTO"}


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
    return CteRegistro(**d)


class RepoPostgres(RepoMemoria):
    def __init__(self, conn: psycopg.Connection):
        super().__init__()
        self.conn = conn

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

    # ------------------------------------------------------------ leitura
    def rotas(self) -> list[Rota]:
        out = []
        for id_, desc, sla, tol, hist in self.conn.execute(
                "SELECT id, descricao, sla_horas, tolerancia_horas, lead_time_historico_h FROM rota WHERE ativo"):
            o, d = desc.split(" → ")
            out.append(Rota(str(id_), o, d, float(sla), float(tol), tuple(float(x) for x in hist)))
        return out

    def montar(self, fonte, clock, params=None) -> Torre:
        t = Torre(fonte, self.rotas(), clock, params)
        t.repo = RepoPostgres(self.conn)
        t.alertas = MotorAlertas(t.params.ciclos_confirmacao)
        self._carregar(t, clock())
        return t

    def _carregar(self, t: Torre, agora: datetime) -> None:
        c, repo = self.conn, t.repo
        self._carregado_em = agora
        corte = agora - JANELA_HISTORICO
        for row in c.execute("""SELECT v.id, v.numero, v.rota_id, ve.placa, coalesce(m.nome,'—'), v.fase, v.situacao,
                v.inicio_em, v.chegada_em, v.chegada_fonte, v.parametros_snapshot, v.version,
                k.pct_sla_consumido, k.eta_p50_em, k.eta_p80_em, k.calculado_em, k.jornada_estado
              FROM viagem v JOIN veiculo ve ON ve.id = v.veiculo_tracao_id
              LEFT JOIN motorista m ON m.id = v.motorista_id
              LEFT JOIN viagem_calculo k ON k.viagem_id = v.id
              WHERE v.fase NOT IN ('ENTREGUE','CANCELADA') OR v.inicio_em >= %s ORDER BY v.numero""", (corte,)):
            (id_, num, rota, placa, mot, fase, sit, ini, cheg, cfonte, snap, ver, pct, p50, p80, calc_em, jor) = row
            s = Snapshot(**snap)
            v = Viagem(str(id_), num, str(rota), placa, mot, [], ini, s, Fase(fase), cheg, cfonte, version=ver)
            pct = float(pct or 0)
            v.calculo = Calculo(pct, pct * s.sla_horas / 100, p50, p80, "SO_TEMPO", Situacao(sit),
                                (jor or {}).get("histerese_ciclos_ok", 0), calc_em)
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
            self._fp_ev[v.id] = self._fp_viagem(v)  # só depois de carregar CT-es e eventos
        for row in c.execute("""SELECT id, tipo, detalhe, status, resolucao, resolvido_em, created_at,
                (SELECT login FROM usuario WHERE id = resolvido_por) FROM conflito
                WHERE status = 'ABERTO' OR resolvido_em >= %s""", (agora - JANELA_RESOLVIDOS,)):
            id_, tipo, det, st, res, res_em, criado, res_por = row
            payload = dict(det["payload"])
            payload["registro"] = _reg_obj(payload["registro"])
            cf = Conflito(str(id_), tipo, det["chave_cte"], det["descricao"], criado, payload, st, res_em, res, res_por)
            repo.conflitos[cf.id] = cf
            self._fp_conf[cf.id] = self._fp_conflito(cf)
        for row in c.execute("""SELECT id, viagem_id, escopo, regra, severidade, mensagem, contexto, status, condicao_ativa,
                aberto_em, reconhecido_em, resolvido_em, ultima_avaliacao_em FROM alerta
                WHERE status <> 'RESOLVIDO' OR resolvido_em >= %s""", (agora - JANELA_RESOLVIDOS,)):
            id_, vid, esc, regra, sev, msg, ctx, st, ativa, aberto, rec_em, res_em, aval = row
            a = Alerta(str(id_), regra, esc, Severidade(sev), msg, aberto, str(vid) if vid else None, st, ativa,
                       ctx.get("ciclos_falsos", 0), aval, ctx.get("reconhecido_por"), rec_em, res_em,
                       ctx.get("resolucao"), list(ctx.get("historico", [])))
            t.alertas.alertas[a.id] = a
            self._fp_alerta[a.id] = _j(asdict(a))
            self._fp_alerta_ev[a.id] = self._fp_alerta_evento(a)

    # ------------------------------------------------------------ fingerprints
    @staticmethod
    def _fp_viagem(v: Viagem) -> str:
        return _j([v.fase.value, v.calculo.situacao.value, v.version, len(v.cte_chaves), v.chegada_em,
                   v.chegada_fonte, v.placa, v.motorista])

    @staticmethod
    def _fp_alerta_evento(a: Alerta) -> str:
        return _j([a.status, a.severidade.value, a.condicao_ativa, a.reconhecido_por])

    @staticmethod
    def _fp_conflito(c: Conflito) -> str:
        return _j([c.status, c.resolucao, c.resolvido_em])

    # ------------------------------------------------------------ escrita
    def _outbox(self, tipo: str, payload: dict) -> None:
        self.conn.execute("INSERT INTO outbox_evento (tipo, payload) VALUES (%s, %s)", (tipo, Jsonb(payload)))

    def _id_veiculo(self, placa: str) -> str:
        return str(self.conn.execute(
            "INSERT INTO veiculo (placa, papel) VALUES (%s, 'TRACAO') ON CONFLICT (placa) DO UPDATE SET placa = EXCLUDED.placa "
            "RETURNING id", (placa,)).fetchone()[0])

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
                        parametros_snapshot, version)
                      VALUES (%(id)s,%(num)s,%(fase)s,%(sit)s,%(vei)s,%(mot)s,%(rota)s,%(ini)s,%(cheg)s,%(cf)s,%(baixa)s,%(ent)s,
                        %(pc)s,%(pa)s,%(snap)s,%(ver)s)
                      ON CONFLICT (id) DO UPDATE SET fase=EXCLUDED.fase, situacao=EXCLUDED.situacao, chegada_em=EXCLUDED.chegada_em,
                        chegada_fonte=EXCLUDED.chegada_fonte, baixa_registrada_em=EXCLUDED.baixa_registrada_em,
                        entregue_em=EXCLUDED.entregue_em, version=EXCLUDED.version""",
                          dict(id=v.id, num=v.numero, fase=v.fase.value, sit=v.calculo.situacao.value,
                               vei=self._id_veiculo(v.placa), mot=self._id_motorista(v.motorista), rota=v.rota_id,
                               ini=v.inicio_em, cheg=v.chegada_em, cf=v.chegada_fonte,
                               baixa=v.chegada_em if v.chegada_fonte == "BAIXA_MANUAL" else None,
                               ent=v.chegada_em if v.fase == Fase.ENTREGUE else None, pc=v.prazo_contratual_em,
                               pa=v.prazo_ajustado_em, snap=Jsonb(snap), ver=v.version))
                self._outbox("viagem.atualizada", {"viagem_id": v.id, "numero": v.numero, "fase": v.fase.value,
                                                   "situacao": v.calculo.situacao.value})
                self._fp_ev[v.id] = fp
            k = v.calculo
            if v.ativa or novo or k.calculado_em:
                c.execute("""INSERT INTO viagem_calculo (viagem_id, calculado_em, motor_versao, eta_modo, eta_p50_em, eta_p80_em,
                        pct_sla_consumido, jornada_estado)
                      VALUES (%s,%s,%s,'SO_TEMPO',%s,%s,%s,%s)
                      ON CONFLICT (viagem_id) DO UPDATE SET calculado_em=EXCLUDED.calculado_em, eta_p50_em=EXCLUDED.eta_p50_em,
                        eta_p80_em=EXCLUDED.eta_p80_em, pct_sla_consumido=EXCLUDED.pct_sla_consumido,
                        jornada_estado=EXCLUDED.jornada_estado""",
                          (v.id, k.calculado_em or agora, v.snapshot.versao_regras, k.eta_p50, k.eta_p80,
                           round(k.pct_sla, 1), Jsonb({"histerese_ciclos_ok": k.ciclos_ok})))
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
        # 5. alertas
        for a in t.alertas.alertas.values():
            fp = _j(asdict(a))
            if self._fp_alerta.get(a.id) == fp:
                continue
            novo = a.id not in self._fp_alerta
            relevante = novo or self._fp_alerta_ev.get(a.id) != self._fp_alerta_evento(a)
            ctx = {"historico": a.historico, "reconhecido_por": a.reconhecido_por, "resolucao": a.resolucao,
                   "ciclos_falsos": a.ciclos_falsos}
            c.execute("""INSERT INTO alerta (id, viagem_id, escopo, regra, regra_versao, severidade, mensagem, contexto, status,
                    condicao_ativa, aberto_em, reconhecido_em, resolvido_em, ultima_avaliacao_em)
                  VALUES (%s,%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                  ON CONFLICT (id) DO UPDATE SET severidade=EXCLUDED.severidade, mensagem=EXCLUDED.mensagem,
                    contexto=EXCLUDED.contexto, status=EXCLUDED.status, condicao_ativa=EXCLUDED.condicao_ativa,
                    reconhecido_em=EXCLUDED.reconhecido_em, resolvido_em=EXCLUDED.resolvido_em,
                    ultima_avaliacao_em=EXCLUDED.ultima_avaliacao_em""",
                      (a.id, a.viagem_id, a.escopo, a.regra, a.severidade.value, a.mensagem, Jsonb(ctx), a.status,
                       a.condicao_ativa, a.aberto_em, a.reconhecido_em, a.resolvido_em, a.ultima_avaliacao_em))
            if relevante:  # ultima_avaliacao_em/mensagem mudam todo ciclo e não geram evento para o painel
                self._outbox("alerta.criado" if novo else "alerta.atualizado",
                             {"alerta_id": a.id, "regra": a.regra, "severidade": a.severidade.value, "status": a.status})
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

    def estado_fonte(self) -> dict:
        r = self.conn.execute("SELECT fonte, finalizado_em, status, erro FROM execucao_ingestao ORDER BY id DESC LIMIT 1").fetchone()
        ok = self.conn.execute("SELECT max(finalizado_em) FROM execucao_ingestao WHERE status='OK'").fetchone()[0]
        if not r:
            return {"nome": None, "ultima_leitura_ok_em": None, "erro": None}
        return {"nome": r[0], "ultima_leitura_ok_em": ok, "erro": r[3] if r[2] == "ERRO" else None}
