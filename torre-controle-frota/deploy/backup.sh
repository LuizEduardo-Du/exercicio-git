#!/usr/bin/env bash
# Backup lógico diário (agendar no cron do servidor). Mantém 14 dias.
set -euo pipefail
DEST=${BACKUP_DIR:-./backups}; DB=${PGDATABASE:-torre}; mkdir -p "$DEST"
ARQ="$DEST/torre_$(date +%Y%m%d_%H%M%S).dump"
pg_dump -Fc -f "$ARQ" "$DB"
( cd "$DEST" && sha256sum "$(basename "$ARQ")" > "$(basename "$ARQ").sha256" )
find "$DEST" -name 'torre_*.dump*' -mtime +14 -delete
echo "$ARQ"
