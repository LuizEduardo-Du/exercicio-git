#!/usr/bin/env bash
# Watchdog FORA dos containers (cron a cada 2 min): avisa se a torre ou o motor pararam.
# Defina AVISO_CMD (ex.: um script que manda e-mail/Teams). Sem ele, só escreve em stderr e sai com 1.
URL=${TORRE_URL:-http://localhost:8000/api/v1/health}
r=$(curl -fsS --max-time 10 "$URL" 2>&1) || { msg="TORRE FORA DO AR: $r"; }
if [ -z "${msg:-}" ]; then
  case "$r" in *'"motor_ok":true'*) exit 0 ;; *) msg="MOTOR PARADO ou dados defasados: $r" ;; esac
fi
echo "$(date -Is) $msg" >&2
[ -n "${AVISO_CMD:-}" ] && $AVISO_CMD "$msg"
exit 1
