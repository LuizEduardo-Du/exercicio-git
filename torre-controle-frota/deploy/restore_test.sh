#!/usr/bin/env bash
# Teste de restauração: restaura o dump mais recente num banco descartável, confere contagens e a cadeia de auditoria.
# Rodar mensalmente e registrar a saída em docs/RESTAURACOES.log.
set -euo pipefail
DEST=${BACKUP_DIR:-./backups}; DB=${PGDATABASE:-torre}; TMP=${DB}_restore_test
ARQ=${1:-$(ls -1t "$DEST"/torre_*.dump | head -1)}
( cd "$(dirname "$ARQ")" && sha256sum -c "$(basename "$ARQ").sha256" >/dev/null ) || { echo "FALHA: checksum do backup"; exit 1; }
dropdb --if-exists "$TMP"; createdb "$TMP"
pg_restore --no-owner --no-privileges -d "$TMP" "$ARQ" 2>/dev/null || true   # avisos de extensão são esperados
T="viagem documento_viagem conflito alerta evento_viagem auditoria usuario"
ok=1
for t in $T; do
  a=$(psql -Atc "select count(*) from $t" "$DB"); b=$(psql -Atc "select count(*) from $t" "$TMP")
  # o banco vivo pode ter avançado depois do dump: exige restaurado <= vivo e > 0 onde o vivo > 0
  if [ "$b" -gt "$a" ] || { [ "$a" -gt 0 ] && [ "$b" -eq 0 ]; }; then ok=0; fi
  printf '%-18s vivo=%-6s restaurado=%s\n' "$t" "$a" "$b"
done
cadeia=$(psql -Atc "select ok from auditoria_verifica()" "$TMP")
echo "cadeia de auditoria íntegra no restaurado: $cadeia"
dropdb "$TMP"
[ "$ok" = 1 ] && [ "$cadeia" = t ] && echo "RESTAURAÇÃO OK ($(date -Is)) $ARQ" || { echo "RESTAURAÇÃO FALHOU"; exit 1; }
