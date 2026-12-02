#!/bin/sh
# Cria o papel da aplicação (sem superusuário). A senha vem do .env.
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<SQL
CREATE ROLE torre_app LOGIN PASSWORD '${TORRE_APP_PASSWORD:?defina TORRE_APP_PASSWORD}';
SQL
