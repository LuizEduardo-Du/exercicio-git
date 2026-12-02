#!/usr/bin/env bash
# Backup diário quando a Torre roda no Docker Compose. Agendar no cron do servidor (veja docs/INSTALACAO.md).
#   ./backup_docker.sh            -> cria backups/torre_AAAAMMDD_HHMMSS.dump (+ .sha256), mantém 14 dias
#   ./backup_docker.sh --testar   -> restaura o backup mais recente num banco descartável e confere contagens e a cadeia de auditoria
set -euo pipefail
cd "$(dirname "$0")"
DEST=${BACKUP_DIR:-./backups}; mkdir -p "$DEST"
dc() { docker compose exec -T db "$@"; }
if [ "${1:-}" = "--testar" ]; then
  ARQ=$(ls -1t "$DEST"/torre_*.dump | head -1)
  ( cd "$DEST" && sha256sum -c "$(basename "$ARQ").sha256" >/dev/null ) || { echo "FALHA: checksum do backup"; exit 1; }
  dc dropdb -U postgres --if-exists torre_restore_test; dc createdb -U postgres torre_restore_test
  dc pg_restore -U postgres --no-owner --no-privileges -d torre_restore_test < "$ARQ" 2>/dev/null || true
  ok=1
  for t in viagem documento_viagem conflito alerta evento_viagem auditoria usuario; do
    a=$(dc psql -U postgres -Atc "select count(*) from $t" torre); b=$(dc psql -U postgres -Atc "select count(*) from $t" torre_restore_test)
    printf '%-18s vivo=%-6s restaurado=%s\n' "$t" "$a" "$b"
    if [ "$b" -gt "$a" ] || { [ "$a" -gt 0 ] && [ "$b" -eq 0 ]; }; then ok=0; fi
  done
  cadeia=$(dc psql -U postgres -Atc "select ok from auditoria_verifica()" torre_restore_test)
  echo "cadeia de auditoria íntegra no restaurado: $cadeia"
  dc dropdb -U postgres torre_restore_test
  [ "$ok" = 1 ] && [ "$cadeia" = t ] && echo "RESTAURAÇÃO OK ($(date -Is)) $ARQ" || { echo "RESTAURAÇÃO FALHOU"; exit 1; }
  exit 0
fi
ARQ="$DEST/torre_$(date +%Y%m%d_%H%M%S).dump"
dc pg_dump -U postgres -Fc torre > "$ARQ"
( cd "$DEST" && sha256sum "$(basename "$ARQ")" > "$(basename "$ARQ").sha256" )
find "$DEST" -name 'torre_*.dump*' -mtime +14 -delete
echo "$ARQ"
