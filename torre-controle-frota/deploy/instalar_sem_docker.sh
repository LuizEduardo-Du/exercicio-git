#!/usr/bin/env bash
# Instala a Torre num Linux SEM Docker (Ubuntu/Debian). Idempotente: pode rodar de novo para atualizar.
#
# Pré-requisitos (como root, uma vez):
#   apt-get install -y python3 python3-venv postgresql postgresql-16-postgis-3 curl     # ajuste "16" à versão do seu PostgreSQL
#
# Uso:
#   sudo ./deploy/instalar_sem_docker.sh                 # instala em /opt/torre, cria banco, migra, semeia dados DEMO, cria serviços systemd
#   Variáveis opcionais: DEST=/opt/torre  DB_NAME=torre  DB_HOST=localhost  DB_PORT=5432  PSQL_ADMIN="sudo -u postgres psql"
#                        COM_SYSTEMD=0 (não cria serviços)  SERVIR_PORTA=8000  TORRE_DEMO=1
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
DEST=${DEST:-/opt/torre}; DB_NAME=${DB_NAME:-torre}; DB_HOST=${DB_HOST:-localhost}; DB_PORT=${DB_PORT:-5432}
PSQL_ADMIN=${PSQL_ADMIN:-"sudo -u postgres psql"}; COM_SYSTEMD=${COM_SYSTEMD:-1}; PORTA=${SERVIR_PORTA:-8000}; DEMO=${TORRE_DEMO:-1}
msg() { printf '\n==> %s\n' "$*"; }
falha() { echo "ERRO: $*" >&2; exit 1; }

msg "1/7 Conferindo pré-requisitos"
command -v python3 >/dev/null || falha "python3 não encontrado"
python3 -c 'import sys; assert sys.version_info >= (3, 11), "precisa de Python 3.11 ou mais novo"' || falha "Python muito antigo"
python3 -c 'import venv' 2>/dev/null || falha "instale python3-venv"
$PSQL_ADMIN -tAc "select 1" >/dev/null 2>&1 || falha "não consegui conectar ao PostgreSQL com: $PSQL_ADMIN"
$PSQL_ADMIN -tAc "select 1 from pg_available_extensions where name='postgis'" | grep -q 1 || falha "extensão PostGIS não instalada (apt-get install postgresql-XX-postgis-3)"

msg "2/7 Copiando o código para $DEST"
mkdir -p "$DEST"
cp -r "$RAIZ/backend" "$RAIZ/frontend" "$DEST/"
mkdir -p "$DEST/data" && cp -r "$RAIZ/data/backtest" "$DEST/data/" 2>/dev/null || true
mkdir -p "$DEST/data/tiles" "$DEST/backups"

msg "3/7 Ambiente Python (venv) e dependências"
python3 -m venv "$DEST/venv"
"$DEST/venv/bin/pip" install -q --upgrade pip
"$DEST/venv/bin/pip" install -q -r "$DEST/backend/requirements.txt"

msg "4/7 Configuração (.env) — senhas geradas só na primeira vez"
ENV="$DEST/torre.env"
if [ ! -f "$ENV" ]; then
  SENHA_APP=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')
  cat > "$ENV" <<EOF
TORRE_DB_DSN=postgresql://torre_app:${SENHA_APP}@${DB_HOST}:${DB_PORT}/${DB_NAME}
TORRE_DB_DSN_ADMIN=postgresql://postgres@${DB_HOST}:${DB_PORT}/${DB_NAME}
TORRE_CICLO_S=60
TORRE_COOKIE_SEGURO=false
TORRE_CONFIAR_PROXY=false
TORRE_RAIZ=${DEST}
EOF
  chmod 600 "$ENV"
  echo "criado $ENV (ajuste TORRE_COOKIE_SEGURO=true e TORRE_CONFIAR_PROXY=true quando colocar HTTPS na frente)"
else
  echo "$ENV já existe: mantido"
fi
set -a; . "$ENV"; set +a
SENHA_APP=$(python3 - <<PY
from urllib.parse import urlparse; print(urlparse("$TORRE_DB_DSN").password)
PY
)

msg "5/7 Banco de dados ($DB_NAME) e papel da aplicação"
$PSQL_ADMIN -tAc "select 1 from pg_roles where rolname='torre_app'" | grep -q 1 \
  && $PSQL_ADMIN -qc "alter role torre_app password '${SENHA_APP}'" \
  || $PSQL_ADMIN -qc "create role torre_app login password '${SENHA_APP}'"
$PSQL_ADMIN -tAc "select 1 from pg_database where datname='${DB_NAME}'" | grep -q 1 || $PSQL_ADMIN -qc "create database ${DB_NAME}"
# a migração roda como superusuário do banco (cria extensões); o DSN admin do .env usa o usuário postgres
export TORRE_DB_DSN_ADMIN
cd "$DEST/backend"
"$DEST/venv/bin/python" -m app.infra.migrar
if [ "$DEMO" = 1 ]; then "$DEST/venv/bin/python" -m app.infra.seed_demo; fi

if [ "$COM_SYSTEMD" = 1 ]; then
  msg "6/7 Serviços systemd (torre-api e torre-worker)"
  cat > /etc/systemd/system/torre-api.service <<EOF
[Unit]
Description=Torre de Controle da Frota - API
After=network.target postgresql.service
[Service]
WorkingDirectory=$DEST/backend
EnvironmentFile=$ENV
ExecStart=$DEST/venv/bin/python -m uvicorn app.api.main:app_factory --factory --host 0.0.0.0 --port $PORTA --proxy-headers
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF
  cat > /etc/systemd/system/torre-worker.service <<EOF
[Unit]
Description=Torre de Controle da Frota - Worker (ciclo de calculo)
After=network.target postgresql.service
[Service]
WorkingDirectory=$DEST/backend
EnvironmentFile=$ENV
ExecStart=$DEST/venv/bin/python -m app.worker.main
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now torre-api torre-worker
else
  msg "6/7 Serviços systemd: pulado (COM_SYSTEMD=0)"
fi

msg "7/7 Pronto"
cat <<EOF
Código ........ $DEST
Configuração .. $ENV
Painel ........ http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORTA   (use HTTPS na frente em produção: docs/INSTALACAO.md §7)
Saúde ......... curl http://localhost:$PORTA/api/v1/health
Usuários DEMO . troque as senhas AGORA: $DEST/venv/bin/python -m app.infra.usuarios_cli trocar-senha --login admin   (docs/INSTALACAO.md §6)
EOF
