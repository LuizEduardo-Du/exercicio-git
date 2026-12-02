from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from ..config import Settings, settings
from ..domain.cascata import calcular_cascata
from ..domain.modelos import Fase, TransicaoInvalida
from ..domain.prazo import cor_painel
from ..infra.db import criar_pool
from ..services.torre import Torre, VersaoConflitante
from ..services.uow import escrita, leitura
from . import seguranca as seg
from .seguranca import COOKIE, COOKIE_CSRF, PERFIS, Usuario, exigir
from .sse import Notificador, gerar_eventos

FRONT = Path(__file__).resolve().parents[3] / "frontend"
TILES = Path(__file__).resolve().parents[3] / "data" / "tiles"


class Login(BaseModel):
    login: str
    senha: str


class MudarFase(BaseModel):
    fase: Fase
    motivo: str


class ResolverConflito(BaseModel):
    acao: str
    motivo: str
    placa: str | None = None
    motorista: str | None = None


class Motivo(BaseModel):
    motivo: str


class ClassificarParada(BaseModel):
    categoria: str
    motivo: str = ""
    observacao: str | None = None


class NovoUsuario(BaseModel):
    nome: str
    login: str = Field(min_length=3)
    senha: str = Field(min_length=8)
    perfil: str
    tipo: str = "PESSOA"
    redes_permitidas: list[str] | None = None


class EditarUsuario(BaseModel):
    perfil: str | None = None
    ativo: bool | None = None
    senha: str | None = Field(None, min_length=8)


def problema(status: int, titulo: str, detalhe: str = "") -> JSONResponse:  # RFC 9457
    return JSONResponse({"type": "about:blank", "title": titulo, "status": status, "detail": detalhe},
                        status_code=status, media_type="application/problem+json")


def viagem_json(t: Torre, v, detalhe: bool = False) -> dict:
    d = jsonable_encoder(v)
    if not detalhe:
        d.pop("eventos", None)
        d.pop("paradas", None)
    d["prazo_contratual_em"] = v.prazo_contratual_em
    d["prazo_ajustado_em"] = v.prazo_ajustado_em
    d["cor"] = cor_painel(v)
    d["rota"] = t.rotas_id[v.rota_id].origem + " → " + t.rotas_id[v.rota_id].destino
    return jsonable_encoder(d)


def create_app(cfg: Settings | None = None, pool=None) -> FastAPI:
    cfg = cfg or settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.pool = pool or criar_pool(cfg.db_dsn)
        app.state.notificador = Notificador(cfg.db_dsn)
        tarefa = asyncio.create_task(app.state.notificador.rodar())
        yield
        tarefa.cancel()
        if pool is None:
            app.state.pool.close()

    app = FastAPI(title="Torre de Controle da Frota — Fase 2", lifespan=lifespan)
    app.state.cfg = cfg
    ip = lambda req: seg.ip_cliente(req, cfg.confiar_proxy)  # noqa: E731

    @app.exception_handler(HTTPException)
    async def _h(_, e: HTTPException):
        return problema(e.status_code, str(e.detail))

    # ------------------------------------------------------------------ auth
    @app.post("/api/v1/auth/login")
    def login(b: Login, req: Request, resp: Response):
        with app.state.pool.connection() as conn:
            try:
                u, _, _ = seg.autenticar(conn, b.login, b.senha, ip(req))
            except HTTPException as e:
                conn.execute("INSERT INTO auditoria (acao, entidade, entidade_id, ip, hash) VALUES ('LOGIN_FALHA','usuario',%s,%s,'')",
                             (b.login[:60], ip(req) or None))
                conn.commit()
                raise e
            dias = cfg.sessao_dispositivo_dias * 24 if u.tipo == "DISPOSITIVO" else cfg.sessao_horas
            token, csrf = seg.criar_sessao(conn, u, dias)
            conn.execute("INSERT INTO auditoria (usuario_id, acao, entidade, entidade_id, ip, hash) VALUES (%s,'LOGIN','usuario',%s,%s,'')",
                         (u.id, u.login, ip(req) or None))
        resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=cfg.cookie_seguro, max_age=int(dias * 3600))
        resp.set_cookie(COOKIE_CSRF, csrf, httponly=False, samesite="strict", secure=cfg.cookie_seguro, max_age=int(dias * 3600))
        return {"login": u.login, "papel": u.perfil, "tipo": u.tipo, "csrf": csrf}

    @app.post("/api/v1/auth/logout")
    def logout(req: Request, resp: Response, u: Usuario = exigir("VISUALIZADOR")):
        with app.state.pool.connection() as conn:
            seg.encerrar_sessao(conn, req.cookies.get(COOKIE))
            conn.execute("INSERT INTO auditoria (usuario_id, acao, ip, hash) VALUES (%s,'LOGOUT',%s,'')", (u.id, ip(req) or None))
        resp.delete_cookie(COOKIE)
        resp.delete_cookie(COOKIE_CSRF)
        return {"ok": True}

    @app.get("/api/v1/auth/me")
    def me(u: Usuario = exigir("VISUALIZADOR")):
        return {"login": u.login, "nome": u.nome, "papel": u.perfil, "tipo": u.tipo,
                "pode_escrever": u.pode("PLANTONISTA"), "pode_supervisionar": u.pode("SUPERVISOR")}

    # ------------------------------------------------------------------ saúde e resumo
    def _resumo(t: Torre, p) -> dict:
        r = t.resumo()
        r["motor"], r["fonte"], r["rastreador"] = p.estado_motor(), p.estado_fonte("ttl"), p.estado_fonte("rastreador")
        return r

    @app.get("/api/v1/health")
    def health():
        try:
            with leitura(app.state.pool) as (t, p):
                r = _resumo(t, p)
        except Exception as e:
            return JSONResponse({"status": "falha", "banco": False, "erro": str(e)}, status_code=503)
        idade = r["motor"]["idade_s"]
        motor_ok = idade is not None and idade < 3 * cfg.ciclo_s  # RF-28: faixa em ≤ 3 ciclos
        erro = r["fonte"]["erro"] or r["rastreador"]["erro"]
        return {"status": "ok" if motor_ok and not erro else "degradado", "banco": True,
                "motor_ok": motor_ok, **jsonable_encoder(r)}

    @app.get("/api/v1/dashboard/resumo")
    def resumo(_: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, p):
            r = _resumo(t, p)
        r["motor"]["parado"] = r["motor"]["idade_s"] is None or r["motor"]["idade_s"] > 3 * cfg.ciclo_s
        return jsonable_encoder(r)

    # ------------------------------------------------------------------ viagens
    @app.get("/api/v1/viagens")
    def viagens(fase: str | None = None, situacao: str | None = None, q: str | None = None,
                _: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            itens = list(t.repo.viagens.values())
            itens = [v for v in itens if v.fase.value == fase] if fase else [v for v in itens if v.ativa]
            if situacao:
                itens = [v for v in itens if v.calculo.situacao.value == situacao]
            if q:
                ql = q.lower()
                itens = [v for v in itens if ql in v.placa.lower() or ql in v.motorista.lower()
                         or any(ql in k.lower() for k in v.cte_chaves)]
            itens.sort(key=lambda v: v.calculo.pct_sla, reverse=True)
            return [viagem_json(t, v) for v in itens]

    @app.get("/api/v1/viagens/{vid}")
    def viagem(vid: str, resp: Response, _: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            v = t.repo.viagens.get(vid)
            if v is None:
                raise HTTPException(404, "viagem não encontrada")
            resp.headers["ETag"] = f'"{v.version}"'
            return viagem_json(t, v, detalhe=True)

    @app.get("/api/v1/viagens/{vid}/cascata")
    def cascata(vid: str, _: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            v = t.repo.viagens.get(vid)
            if v is None:
                raise HTTPException(404, "viagem não encontrada")
            c = calcular_cascata(v, t.clock())
            return {"total_h": round(c.total_h, 2), "incompleta": c.incompleta, "cobertura_pct": round(c.cobertura_pct, 1),
                    "segmentos": {k: round(x, 2) for k, x in c.segmentos.items()},
                    "extraordinarias": {k: round(x, 2) for k, x in c.extraordinarias.items()},
                    "soma_h": round(c.soma_h(), 2)}

    @app.get("/api/v1/viagens/{vid}/timeline")
    def timeline(vid: str, _: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            v = t.repo.viagens.get(vid)
            if v is None:
                raise HTTPException(404, "viagem não encontrada")
            itens = [{"em": e.em, "eixo": e.tipo, "texto": e.detalhe, "autor": e.autor} for e in v.eventos]
            itens += [{"em": a.aberto_em, "eixo": "ALERTA", "texto": f"{a.regra} ({a.severidade.value}) — {a.mensagem}",
                       "autor": "sistema", "status": a.status} for a in t.alertas.alertas.values() if a.viagem_id == vid]
            return jsonable_encoder(sorted(itens, key=lambda x: x["em"]))

    @app.get("/api/v1/viagens/{vid}/posicoes")
    def posicoes(vid: str, desde: str | None = None, _: Usuario = exigir("VISUALIZADOR")):
        with app.state.pool.connection() as c:
            r = c.execute("SELECT veiculo_tracao_id, inicio_em FROM viagem WHERE id = %s", (vid,)).fetchone()
            if r is None:
                raise HTTPException(404, "viagem não encontrada")
            ini = desde or (r[1] - timedelta(hours=1)).isoformat()
            rows = c.execute("SELECT registrado_em, ST_Y(geom::geometry), ST_X(geom::geometry), velocidade_kmh FROM posicao "
                             "WHERE veiculo_id=%s AND registrado_em >= %s AND geom IS NOT NULL ORDER BY registrado_em LIMIT 20000",
                             (r[0], ini)).fetchall()
        passo = max(1, len(rows) // 2000)  # no máximo ~2000 pontos para o mapa
        return jsonable_encoder({"total": len(rows), "pontos": [[a, b, c_, float(d or 0)] for a, b, c_, d in rows[::passo]]})

    @app.get("/api/v1/mapa/base")
    def mapa_base(_: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            rota = next(iter(t.rotas_id.values()), None)
            return {"locais": [{"id": loc.id, "nome": loc.nome, "tipo": loc.tipo, "lat": loc.lat, "lon": loc.lon,
                                "raio_m": loc.raio_m} for loc in t.locais],
                    "corredor": [[lo, la] for la, lo in (rota.corredor if rota else ())],
                    "pmtiles": (TILES / "bahia.pmtiles").exists()}

    @app.get("/tiles/{nome}.pmtiles")
    def tiles(nome: str):
        arq = TILES / f"{nome}.pmtiles"
        if "/" in nome or not arq.exists():
            raise HTTPException(404, "arquivo de mapa não instalado (veja tools/gerar_pmtiles.md)")
        return FileResponse(arq, media_type="application/octet-stream")  # suporta Range (necessário ao PMTiles)

    @app.post("/api/v1/paradas/{pid}/classificar")
    def classificar_parada(pid: str, b: ClassificarParada, req: Request, u: Usuario = exigir("PLANTONISTA")):
        with app.state.pool.connection() as c:
            r = c.execute("SELECT viagem_id FROM parada WHERE id = %s", (pid,)).fetchone()
        if r is None:
            raise HTTPException(404, "parada não encontrada")
        with escrita(app.state.pool, None) as (t, p):
            vid = str(r[0])
            if vid not in t.repo.viagens:
                raise HTTPException(404, "viagem fora da janela de processamento")
            par = next(x for x in t.repo.viagens[vid].paradas if x.id == pid)
            antes = {"categoria": par.categoria, "motivo": par.motivo}
            try:
                v = t.classificar_parada(vid, pid, b.categoria, b.motivo, b.observacao, u.login)
            except TransicaoInvalida as e:
                raise HTTPException(422, str(e))
            p.auditar(u.id, "PARADA_CLASSIFICADA", "parada", pid, antes,
                      {"categoria": b.categoria, "motivo": b.motivo, "observacao": b.observacao}, ip(req) or None)
            return {"ok": True, "prazo_ajustado_em": jsonable_encoder(v.prazo_ajustado_em)}

    @app.get("/api/v1/kpis/qualidade-baixa")
    def qualidade_baixa(agrupar: str = "cliente", _: Usuario = exigir("VISUALIZADOR")):
        """RF-24: atraso entre a entrada na geocerca do destino e a baixa manual. Baixa tardia infla o lead time."""
        if agrupar not in ("cliente", "usuario"):
            raise HTTPException(422, "agrupar deve ser cliente ou usuario")
        grupo = "coalesce(v.cliente, '—')" if agrupar == "cliente" else "coalesce(e.autor, '—')"
        with app.state.pool.connection() as c:
            rows = c.execute(f"""SELECT {grupo} AS g, count(*),
                  avg(x.h), percentile_cont(0.5) WITHIN GROUP (ORDER BY x.h), max(x.h)
                FROM viagem v
                LEFT JOIN LATERAL (SELECT autor FROM evento_viagem WHERE viagem_id = v.id AND tipo = 'FASE'
                                   AND payload->>'detalhe' LIKE '%%→ ENTREGUE%%' ORDER BY id DESC LIMIT 1) e ON true
                CROSS JOIN LATERAL (SELECT extract(epoch FROM (v.baixa_registrada_em - v.chegada_destino_geocerca_em)) / 3600 AS h) x
                WHERE v.baixa_registrada_em IS NOT NULL AND v.chegada_destino_geocerca_em IS NOT NULL
                GROUP BY 1 ORDER BY 3 DESC""").fetchall()
        return [{"grupo": g, "viagens": n, "media_h": round(float(m), 2), "mediana_h": round(float(md), 2), "max_h": round(float(mx), 2)}
                for g, n, m, md, mx in rows]

    @app.get("/api/v1/kpis/cascata")
    def kpi_cascata(_: Usuario = exigir("VISUALIZADOR")):
        """Média das horas por segmento da cascata (viagens ativas e dos últimos 30 dias)."""
        with app.state.pool.connection() as c:
            r = c.execute("""SELECT count(*), avg(h_patio_origem), avg(h_direcao), avg(h_orcada), avg(h_extraordinaria_justificada),
                       avg(h_nao_justificada), avg(h_pendente), avg(h_destino) FROM viagem_calculo k
                     JOIN viagem v ON v.id = k.viagem_id WHERE k.h_patio_origem IS NOT NULL
                       AND v.fase <> 'CANCELADA' AND v.inicio_em > now() - interval '30 days'""").fetchone()
        nomes = ["PATIO_ORIGEM", "DIRECAO", "ORCADO", "EXTRAORDINARIO", "NAO_JUSTIFICADO", "PENDENTE", "DESTINO"]
        return {"viagens": r[0], "media_h": {n: round(float(x or 0), 2) for n, x in zip(nomes, r[1:])}}

    @app.patch("/api/v1/viagens/{vid}/fase")
    def fase(vid: str, b: MudarFase, req: Request, if_match: str | None = Header(None),
             u: Usuario = exigir("PLANTONISTA")):
        ver = int(if_match.strip('"')) if if_match and if_match.strip('"').isdigit() else None
        with escrita(app.state.pool, None) as (t, p):
            v = t.repo.viagens.get(vid)
            if v is None:
                raise HTTPException(404, "viagem não encontrada")
            antes = {"fase": v.fase.value, "version": v.version}
            try:
                t.mudar_fase_manual(vid, b.fase, b.motivo, u.login, ver)
            except VersaoConflitante as e:
                raise HTTPException(412, str(e))
            except TransicaoInvalida as e:
                raise HTTPException(422, str(e))
            p.auditar(u.id, "VIAGEM_FASE", "viagem", vid, antes, {"fase": v.fase.value, "motivo": b.motivo}, ip(req) or None)
            return viagem_json(t, v)

    # ------------------------------------------------------------------ conflitos
    @app.get("/api/v1/conflitos")
    def conflitos(status: str | None = None, _: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            out = []
            for c in t.repo.conflitos.values():
                if status and c.status != status:
                    continue
                d = jsonable_encoder({k: v for k, v in c.__dict__.items() if k != "payload"})
                d["registro"] = jsonable_encoder(c.payload.get("registro"))
                out.append(d)
            return sorted(out, key=lambda c: c["criado_em"])

    @app.post("/api/v1/conflitos/{cid}/resolver")
    def resolver_conflito(cid: str, b: ResolverConflito, req: Request, u: Usuario = exigir("PLANTONISTA")):
        if b.acao == "CANCELAR_VIAGEM" and not u.pode("SUPERVISOR"):
            raise HTTPException(403, "cancelar viagem exige perfil SUPERVISOR ou superior")
        with escrita(app.state.pool, None) as (t, p):
            if cid not in t.repo.conflitos:
                raise HTTPException(404, "conflito não encontrado")
            try:
                t.resolver_conflito(cid, b.acao, b.motivo, u.login, b.placa, b.motorista)
            except (ValueError, TransicaoInvalida) as e:
                raise HTTPException(422, str(e))
            p.auditar(u.id, "CONFLITO_RESOLVIDO", "conflito", cid, None,
                      {"acao": b.acao, "motivo": b.motivo, "placa": b.placa}, ip(req) or None)
        return {"ok": True}

    # ------------------------------------------------------------------ alertas
    @app.get("/api/v1/alertas")
    def alertas(status: str | None = None, severidade: str | None = None, regra: str | None = None,
                _: Usuario = exigir("VISUALIZADOR")):
        with leitura(app.state.pool) as (t, _p):
            itens = list(t.alertas.alertas.values())
            itens = [a for a in itens if a.status == status] if status else [a for a in itens if a.status != "RESOLVIDO"]
            if severidade:
                itens = [a for a in itens if a.severidade.value == severidade]
            if regra:
                itens = [a for a in itens if a.regra == regra]
            ordem = {"CRITICO": 0, "ATENCAO": 1, "INFO": 2}
            itens.sort(key=lambda a: (ordem[a.severidade.value], a.aberto_em))
            return jsonable_encoder(itens)

    @app.post("/api/v1/alertas/{aid}/reconhecer")
    def reconhecer(aid: str, req: Request, u: Usuario = exigir("PLANTONISTA")):
        with escrita(app.state.pool, None) as (t, p):
            if aid not in t.alertas.alertas:
                raise HTTPException(404, "alerta não encontrado")
            a = t.alertas.reconhecer(aid, u.login, t.clock())
            p.auditar(u.id, "ALERTA_ACK", "alerta", aid, None, {"regra": a.regra}, ip(req) or None)
            return jsonable_encoder(a)

    @app.post("/api/v1/alertas/{aid}/resolver")
    def resolver_alerta(aid: str, b: Motivo, req: Request, u: Usuario = exigir("PLANTONISTA")):
        with escrita(app.state.pool, None) as (t, p):
            if aid not in t.alertas.alertas:
                raise HTTPException(404, "alerta não encontrado")
            try:
                a = t.alertas.resolver(aid, b.motivo, u.login, t.clock())
            except ValueError as e:
                raise HTTPException(422, str(e))
            p.auditar(u.id, "ALERTA_RESOLVIDO", "alerta", aid, None, {"motivo": b.motivo}, ip(req) or None)
            return jsonable_encoder(a)

    # ------------------------------------------------------------------ SSE
    @app.get("/api/v1/stream/eventos")
    async def stream(req: Request, _: Usuario = exigir("VISUALIZADOR"), last_event_id: str | None = Header(None)):
        ultimo = int(last_event_id) if last_event_id and last_event_id.isdigit() else None
        return StreamingResponse(
            gerar_eventos(app.state.pool, app.state.notificador, ultimo, req.is_disconnected),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})

    # ------------------------------------------------------------------ admin
    @app.get("/api/v1/admin/usuarios")
    def listar_usuarios(_: Usuario = exigir("ADMIN")):
        with app.state.pool.connection() as c:
            rows = c.execute("SELECT id, nome, login, tipo, perfil, ativo, falhas_login, bloqueado_ate FROM usuario ORDER BY login").fetchall()
        return jsonable_encoder([dict(zip(("id", "nome", "login", "tipo", "perfil", "ativo", "falhas_login", "bloqueado_ate"), r)) for r in rows])

    @app.post("/api/v1/admin/usuarios", status_code=201)
    def criar_usuario(b: NovoUsuario, req: Request, u: Usuario = exigir("ADMIN")):
        if b.perfil not in PERFIS or b.tipo not in ("PESSOA", "DISPOSITIVO"):
            raise HTTPException(422, "perfil/tipo inválido")
        if b.tipo == "DISPOSITIVO" and not b.redes_permitidas:
            raise HTTPException(422, "dispositivo exige redes_permitidas")
        with app.state.pool.connection() as c:
            if c.execute("SELECT 1 FROM usuario WHERE login=%s", (b.login,)).fetchone():
                raise HTTPException(409, "login já existe")
            novo = c.execute("INSERT INTO usuario (nome, login, senha_hash, tipo, perfil, redes_permitidas) "
                             "VALUES (%s,%s,%s,%s,%s,%s::cidr[]) RETURNING id",
                             (b.nome, b.login, seg.hash_senha(b.senha), b.tipo, b.perfil, b.redes_permitidas)).fetchone()[0]
            c.execute("INSERT INTO auditoria (usuario_id, acao, entidade, entidade_id, depois, ip, hash) VALUES (%s,'USUARIO_CRIADO','usuario',%s,%s,%s,'')",
                      (u.id, str(novo), Jsonb({"login": b.login, "perfil": b.perfil, "tipo": b.tipo}), ip(req) or None))
        return {"id": str(novo)}

    @app.patch("/api/v1/admin/usuarios/{uid}")
    def editar_usuario(uid: str, b: EditarUsuario, req: Request, u: Usuario = exigir("ADMIN")):
        if b.perfil is not None and b.perfil not in PERFIS:
            raise HTTPException(422, "perfil inválido")
        with app.state.pool.connection() as c:
            if not c.execute("SELECT 1 FROM usuario WHERE id=%s", (uid,)).fetchone():
                raise HTTPException(404, "usuário não encontrado")
            if b.perfil is not None:
                c.execute("UPDATE usuario SET perfil=%s WHERE id=%s", (b.perfil, uid))
            if b.ativo is not None:
                c.execute("UPDATE usuario SET ativo=%s WHERE id=%s", (b.ativo, uid))
                if not b.ativo:
                    c.execute("DELETE FROM sessao WHERE usuario_id=%s", (uid,))
            if b.senha:
                c.execute("UPDATE usuario SET senha_hash=%s, falhas_login=0, bloqueado_ate=NULL WHERE id=%s", (seg.hash_senha(b.senha), uid))
                c.execute("DELETE FROM sessao WHERE usuario_id=%s", (uid,))
            c.execute("INSERT INTO auditoria (usuario_id, acao, entidade, entidade_id, depois, ip, hash) VALUES (%s,'USUARIO_EDITADO','usuario',%s,%s,%s,'')",
                      (u.id, uid, Jsonb({"perfil": b.perfil, "ativo": b.ativo, "senha_trocada": bool(b.senha)}), ip(req) or None))
        return {"ok": True}

    @app.get("/api/v1/admin/auditoria/verificar")
    def verificar_auditoria(_: Usuario = exigir("GESTOR")):
        with app.state.pool.connection() as c:
            ok, total, quebrado = c.execute("SELECT * FROM auditoria_verifica()").fetchone()
        return {"cadeia_integra": ok, "registros": total, "primeiro_id_quebrado": quebrado}

    @app.get("/api/v1/admin/auditoria")
    def listar_auditoria(limite: int = 100, _: Usuario = exigir("GESTOR")):
        with app.state.pool.connection() as c:
            rows = c.execute("SELECT id, ocorrido_em, usuario_id, acao, entidade, entidade_id, host(ip) FROM auditoria ORDER BY id DESC LIMIT %s",
                             (min(limite, 500),)).fetchall()
        return jsonable_encoder([dict(zip(("id", "ocorrido_em", "usuario_id", "acao", "entidade", "entidade_id", "ip"), r)) for r in rows])

    @app.get("/")
    def raiz():
        return FileResponse(FRONT / "index.html")

    if FRONT.exists():
        app.mount("/static", StaticFiles(directory=FRONT), name="static")
    return app


def app_factory() -> FastAPI:
    return create_app()
