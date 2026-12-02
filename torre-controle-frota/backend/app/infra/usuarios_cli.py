"""Administração de usuários pela linha de comando (não precisa da API nem de login).

  python -m app.infra.usuarios_cli criar-admin  --login maria --nome "Maria Souza"
  python -m app.infra.usuarios_cli trocar-senha --login plantonista
  python -m app.infra.usuarios_cli desativar    --login visualizador
  python -m app.infra.usuarios_cli listar

A senha é pedida no terminal (ou vem de TORRE_NOVA_SENHA, para scripts). Mínimo de 10 caracteres.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

import psycopg
from argon2 import PasswordHasher

from ..config import settings


def _senha() -> str:
    s = os.environ.get("TORRE_NOVA_SENHA") or getpass.getpass("Nova senha (mín. 10 caracteres): ")
    if len(s) < 10:
        raise SystemExit("senha curta demais (mínimo 10 caracteres)")
    if not os.environ.get("TORRE_NOVA_SENHA") and getpass.getpass("Repita a senha: ") != s:
        raise SystemExit("as senhas não conferem")
    return s


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("acao", choices=["criar-admin", "trocar-senha", "desativar", "listar"])
    ap.add_argument("--login")
    ap.add_argument("--nome")
    a = ap.parse_args(argv)
    with psycopg.connect(settings().db_dsn_admin, autocommit=True) as c:
        if a.acao == "listar":
            for r in c.execute("SELECT login, nome, perfil, tipo, ativo FROM usuario ORDER BY login"):
                print("%-16s %-28s %-12s %-11s %s" % (r[0], r[1], r[2], r[3], "ativo" if r[4] else "INATIVO"))
            return
        if not a.login:
            raise SystemExit("informe --login")
        if a.acao == "criar-admin":
            if not a.nome:
                raise SystemExit("informe --nome")
            if c.execute("SELECT 1 FROM usuario WHERE login=%s", (a.login,)).fetchone():
                raise SystemExit("esse login já existe")
            c.execute("INSERT INTO usuario (nome, login, senha_hash, tipo, perfil) VALUES (%s,%s,%s,'PESSOA','ADMIN')",
                      (a.nome, a.login, PasswordHasher().hash(_senha())))
            print("administrador criado:", a.login)
        elif a.acao == "trocar-senha":
            n = c.execute("UPDATE usuario SET senha_hash=%s, falhas_login=0, bloqueado_ate=NULL WHERE login=%s",
                          (PasswordHasher().hash(_senha()), a.login)).rowcount
            if not n:
                raise SystemExit("usuário não encontrado")
            c.execute("DELETE FROM sessao WHERE usuario_id = (SELECT id FROM usuario WHERE login=%s)", (a.login,))
            print("senha trocada (sessões abertas foram encerradas):", a.login)
        else:
            n = c.execute("UPDATE usuario SET ativo=false WHERE login=%s", (a.login,)).rowcount
            c.execute("DELETE FROM sessao WHERE usuario_id = (SELECT id FROM usuario WHERE login=%s)", (a.login,))
            print("desativado:" if n else "não encontrado:", a.login)


if __name__ == "__main__":
    sys.exit(main())
