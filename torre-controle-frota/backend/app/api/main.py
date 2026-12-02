from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..domain.modelos import Fase, TransicaoInvalida
from ..domain.prazo import cor_painel
from ..services.demo import criar_torre_demo
from ..services.torre import Torre, VersaoConflitante
from .seguranca import Sessoes, Usuario, usuarios_demo

COOKIE = "torre_sessao"
FRONT = Path(__file__).resolve().parents[3] / "frontend"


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


def problema(status: int, titulo: str, detalhe: str = "") -> JSONResponse:  # RFC 9457
    return JSONResponse({"type": "about:blank", "title": titulo, "status": status, "detail": detalhe},
                        status_code=status, media_type="application/problem+json")


def viagem_json(t: Torre, v) -> dict:
    d = jsonable_encoder(v)
    d["prazo_contratual_em"] = v.prazo_contratual_em
    d["prazo_ajustado_em"] = v.prazo_ajustado_em
    d["cor"] = cor_painel(v)
    d["rota"] = t.rotas_id[v.rota_id].origem + " → " + t.rotas_id[v.rota_id].destino
    return jsonable_encoder(d)


def create_app(torre: Torre | None = None, iniciar_ciclo: bool = True) -> FastAPI:
    t = torre or criar_torre_demo()
    usuarios, sessoes = usuarios_demo(), Sessoes()
    intervalo = float(os.environ.get("TORRE_CICLO_S", "60"))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        t.ciclo()
        tarefa = None
        if iniciar_ciclo:
            async def laco():
                while True:
                    await asyncio.sleep(intervalo)
                    try:
                        t.ciclo()
                    except Exception:  # o motor não pode morrer por um ciclo ruim
                        pass
            tarefa = asyncio.create_task(laco())
        yield
        if tarefa:
            tarefa.cancel()

    app = FastAPI(title="Torre de Controle da Frota — Fase 1 (dados fictícios)", lifespan=lifespan)
    app.state.torre = t

    def atual(req: Request) -> Usuario:
        u = sessoes.obter(req.cookies.get(COOKIE))
        if u is None:
            raise HTTPException(401, "login necessário")
        return u

    def escrita(u: Usuario = Depends(atual)) -> Usuario:
        if u.papel == "TV":
            raise HTTPException(403, "conta de TV é somente leitura")
        return u

    @app.exception_handler(HTTPException)
    async def _h(_, e: HTTPException):
        return problema(e.status_code, str(e.detail))

    @app.post("/api/v1/auth/login")
    def login(b: Login, resp: Response):
        u = usuarios.get(b.login)
        if u is None or not u.confere(b.senha):
            raise HTTPException(401, "credenciais inválidas")
        resp.set_cookie(COOKIE, sessoes.criar(u), httponly=True, samesite="strict",
                        max_age=60 * 60 * 24 * 30 if u.papel == "TV" else 60 * 60 * 12)
        return {"login": u.login, "papel": u.papel}

    @app.post("/api/v1/auth/logout")
    def logout(req: Request, resp: Response):
        sessoes.encerrar(req.cookies.get(COOKIE))
        resp.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/v1/auth/me")
    def me(u: Usuario = Depends(atual)):
        return {"login": u.login, "papel": u.papel}

    @app.get("/api/v1/health")
    def health():
        r = t.resumo()
        idade = r["motor"]["idade_s"]
        motor_ok = idade is not None and idade < 3 * intervalo
        return {"status": "ok" if motor_ok and not r["fonte"]["erro"] else "degradado",
                "motor_ok": motor_ok, **jsonable_encoder(r)}

    @app.get("/api/v1/dashboard/resumo")
    def resumo(_: Usuario = Depends(atual)):
        return jsonable_encoder(t.resumo())

    @app.get("/api/v1/viagens")
    def viagens(fase: str | None = None, situacao: str | None = None, q: str | None = None,
                _: Usuario = Depends(atual)):
        itens = list(t.repo.viagens.values())
        if fase:
            itens = [v for v in itens if v.fase.value == fase]
        else:
            itens = [v for v in itens if v.ativa]
        if situacao:
            itens = [v for v in itens if v.calculo.situacao.value == situacao]
        if q:
            ql = q.lower()
            itens = [v for v in itens if ql in v.placa.lower() or ql in v.motorista.lower()
                     or any(ql in k.lower() for k in v.cte_chaves)]
        itens.sort(key=lambda v: v.calculo.pct_sla, reverse=True)  # mais consumidas primeiro
        return [viagem_json(t, v) for v in itens]

    @app.get("/api/v1/viagens/{vid}")
    def viagem(vid: str, resp: Response, _: Usuario = Depends(atual)):
        v = t.repo.viagens.get(vid)
        if v is None:
            raise HTTPException(404, "viagem não encontrada")
        resp.headers["ETag"] = f'"{v.version}"'
        return viagem_json(t, v)

    @app.patch("/api/v1/viagens/{vid}/fase")
    def fase(vid: str, b: MudarFase, if_match: str | None = Header(None), u: Usuario = Depends(escrita)):
        if vid not in t.repo.viagens:
            raise HTTPException(404, "viagem não encontrada")
        ver = int(if_match.strip('"')) if if_match and if_match.strip('"').isdigit() else None
        try:
            v = t.mudar_fase_manual(vid, b.fase, b.motivo, u.login, ver)
        except VersaoConflitante as e:
            raise HTTPException(412, str(e))
        except TransicaoInvalida as e:
            raise HTTPException(422, str(e))
        return viagem_json(t, v)

    @app.get("/api/v1/conflitos")
    def conflitos(status: str | None = None, _: Usuario = Depends(atual)):
        out = []
        for c in t.repo.conflitos.values():
            if status and c.status != status:
                continue
            d = jsonable_encoder({k: v for k, v in c.__dict__.items() if k != "payload"})
            reg = c.payload.get("registro")
            d["registro"] = jsonable_encoder(reg)
            out.append(d)
        return sorted(out, key=lambda c: c["criado_em"])

    @app.post("/api/v1/conflitos/{cid}/resolver")
    def resolver_conflito(cid: str, b: ResolverConflito, u: Usuario = Depends(escrita)):
        if cid not in t.repo.conflitos:
            raise HTTPException(404, "conflito não encontrado")
        try:
            t.resolver_conflito(cid, b.acao, b.motivo, u.login, b.placa, b.motorista)
        except (ValueError, TransicaoInvalida) as e:
            raise HTTPException(422, str(e))
        return {"ok": True}

    @app.get("/api/v1/alertas")
    def alertas(status: str | None = None, severidade: str | None = None, regra: str | None = None,
                _: Usuario = Depends(atual)):
        itens = list(t.alertas.alertas.values())
        if status:
            itens = [a for a in itens if a.status == status]
        else:
            itens = [a for a in itens if a.status != "RESOLVIDO"]
        if severidade:
            itens = [a for a in itens if a.severidade.value == severidade]
        if regra:
            itens = [a for a in itens if a.regra == regra]
        ordem = {"CRITICO": 0, "ATENCAO": 1, "INFO": 2}
        itens.sort(key=lambda a: (ordem[a.severidade.value], a.aberto_em))
        return jsonable_encoder(itens)

    @app.post("/api/v1/alertas/{aid}/reconhecer")
    def reconhecer(aid: str, u: Usuario = Depends(escrita)):
        if aid not in t.alertas.alertas:
            raise HTTPException(404, "alerta não encontrado")
        return jsonable_encoder(t.alertas.reconhecer(aid, u.login, t.clock()))

    @app.post("/api/v1/alertas/{aid}/resolver")
    def resolver_alerta(aid: str, b: Motivo, u: Usuario = Depends(escrita)):
        if aid not in t.alertas.alertas:
            raise HTTPException(404, "alerta não encontrado")
        try:
            return jsonable_encoder(t.alertas.resolver(aid, b.motivo, u.login, t.clock()))
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.get("/")
    def raiz():
        return FileResponse(FRONT / "index.html")

    if FRONT.exists():
        app.mount("/static", StaticFiles(directory=FRONT), name="static")
    return app


def app_factory() -> FastAPI:
    return create_app()
