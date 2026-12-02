"""Login simples da Fase 1 (scrypt + sessão em memória). RBAC completo e Argon2id: Fase 2."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass


def hash_senha(senha: str, sal: bytes) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=sal, n=2**14, r=8, p=1)


@dataclass
class Usuario:
    login: str
    papel: str  # PLANTONISTA | SUPERVISOR | TV
    sal: bytes
    hash: bytes

    def confere(self, senha: str) -> bool:
        return hmac.compare_digest(hash_senha(senha, self.sal), self.hash)


def _u(login: str, papel: str, senha: str) -> Usuario:
    sal = secrets.token_bytes(16)
    return Usuario(login, papel, sal, hash_senha(senha, sal))


def usuarios_demo() -> dict[str, Usuario]:
    """Usuários FICTÍCIOS de demonstração. Nunca usar em produção."""
    return {u.login: u for u in (
        _u("plantonista", "PLANTONISTA", "plantao123"),
        _u("supervisor", "SUPERVISOR", "super123"),
        _u("tv", "TV", "tv-sala-123"),  # conta de dispositivo, somente leitura (RF-31)
    )}


class Sessoes:
    def __init__(self) -> None:
        self._s: dict[str, Usuario] = {}

    def criar(self, u: Usuario) -> str:
        tok = secrets.token_urlsafe(32)
        self._s[tok] = u
        return tok

    def obter(self, tok: str | None) -> Usuario | None:
        return self._s.get(tok or "")

    def encerrar(self, tok: str | None) -> None:
        self._s.pop(tok or "", None)
