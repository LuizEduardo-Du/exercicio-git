"""Autenticação (Argon2id), sessões no banco, RBAC por perfil, CSRF e restrição de rede para dispositivos."""
from __future__ import annotations

import hashlib
import ipaddress
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request

PERFIS = ["VISUALIZADOR", "PLANTONISTA", "SUPERVISOR", "GESTOR", "ADMIN"]
COOKIE = "torre_sessao"
COOKIE_CSRF = "torre_csrf"
MAX_FALHAS, BLOQUEIO_MIN = 5, 15
_ph = PasswordHasher()
_DUMMY = _ph.hash("senha-inexistente")  # iguala o tempo de resposta de usuário inexistente


@dataclass
class Usuario:
    id: str
    login: str
    nome: str
    perfil: str
    tipo: str
    csrf: str = ""

    def pode(self, minimo: str) -> bool:
        if self.tipo == "DISPOSITIVO" and minimo != "VISUALIZADOR":
            return False  # conta de dispositivo é sempre somente leitura
        return PERFIS.index(self.perfil) >= PERFIS.index(minimo)


def hash_senha(senha: str) -> str:
    return _ph.hash(senha)


def ip_cliente(req: Request, confiar_proxy: bool) -> str:
    if confiar_proxy and (xff := req.headers.get("x-forwarded-for")):
        return xff.split(",")[0].strip()
    return req.client.host if req.client else ""


def ip_na_rede(ip: str, redes: list | None) -> bool:
    if not redes:
        return False
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in ipaddress.ip_network(str(r), strict=False) for r in redes)


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def autenticar(conn, login: str, senha: str, ip: str) -> tuple[Usuario, list | None, str | None]:
    """Valida credenciais com bloqueio por tentativas. Levanta HTTPException(401/423)."""
    r = conn.execute("SELECT id, nome, senha_hash, tipo, perfil, redes_permitidas, falhas_login, bloqueado_ate, ativo, now() "
                     "FROM usuario WHERE login = %s", (login,)).fetchone()
    if r is None:
        try:
            _ph.verify(_DUMMY, senha)
        except VerifyMismatchError:
            pass
        raise HTTPException(401, "credenciais inválidas")
    id_, nome, h, tipo, perfil, redes, falhas, bloq, ativo, agora = r
    if bloq and bloq > agora:
        raise HTTPException(423, "conta temporariamente bloqueada por excesso de tentativas")
    try:
        _ph.verify(h, senha)
    except VerifyMismatchError:
        falhas += 1
        conn.execute("UPDATE usuario SET falhas_login=%s, bloqueado_ate=%s WHERE id=%s",
                     (falhas, agora + timedelta(minutes=BLOQUEIO_MIN) if falhas >= MAX_FALHAS else None, id_))
        conn.commit()  # a falha precisa persistir mesmo com o 401
        raise HTTPException(401, "credenciais inválidas")
    if not ativo:
        raise HTTPException(401, "credenciais inválidas")
    if tipo == "DISPOSITIVO" and not ip_na_rede(ip, redes):
        raise HTTPException(403, "dispositivo fora das redes permitidas")
    conn.execute("UPDATE usuario SET falhas_login=0, bloqueado_ate=NULL WHERE id=%s", (id_,))
    return Usuario(str(id_), login, nome, perfil, tipo), redes, None


def criar_sessao(conn, u: Usuario, horas: float) -> tuple[str, str]:
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    conn.execute("INSERT INTO sessao (token_hash, usuario_id, csrf, expira_em) VALUES (%s,%s,%s,%s)",
                 (_h(token), u.id, csrf, datetime.now(timezone.utc) + timedelta(hours=horas)))
    return token, csrf


def sessao_do_cookie(conn, token: str | None, ip: str) -> Usuario | None:
    if not token:
        return None
    r = conn.execute("""SELECT u.id, u.login, u.nome, u.perfil, u.tipo, s.csrf, u.redes_permitidas FROM sessao s
          JOIN usuario u ON u.id = s.usuario_id WHERE s.token_hash = %s AND s.expira_em > now() AND u.ativo""",
                     (_h(token),)).fetchone()
    if r is None:
        return None
    if r[4] == "DISPOSITIVO" and not ip_na_rede(ip, r[6]):
        return None
    return Usuario(str(r[0]), r[1], r[2], r[3], r[4], r[5])


def encerrar_sessao(conn, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessao WHERE token_hash = %s", (_h(token),))


def exigir(minimo: str):
    """Dependência FastAPI: autentica, aplica CSRF em métodos de escrita e confere o perfil mínimo."""
    def dep(req: Request) -> Usuario:
        app = req.app
        with app.state.pool.connection() as conn:
            u = sessao_do_cookie(conn, req.cookies.get(COOKIE), ip_cliente(req, app.state.cfg.confiar_proxy))
        if u is None:
            raise HTTPException(401, "login necessário")
        if req.method not in ("GET", "HEAD", "OPTIONS"):
            enviado = req.headers.get("x-csrf-token", "")
            if not secrets.compare_digest(enviado, u.csrf):
                raise HTTPException(403, "token CSRF ausente ou inválido")
        if not u.pode(minimo):
            raise HTTPException(403, f"requer perfil {minimo} ou superior (conta {u.tipo.lower()}/{u.perfil.lower()})")
        return u
    return Depends(dep)
