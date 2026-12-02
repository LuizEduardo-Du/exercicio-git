# Runbook (Fase 2)

## Subir (desenvolvimento, sem Docker)
```bash
tools/dev_db.sh start                                  # PostgreSQL 16 + PostGIS na porta 5433
cd backend && pip install -r requirements.txt
python -m app.infra.migrar && python -m app.infra.seed_demo      # migrações + dados/usuários FICTÍCIOS
TORRE_CICLO_S=60 python -m app.worker.main &                      # worker (pode subir 2: só o líder trabalha)
python -m uvicorn app.api.main:app_factory --factory --port 8000
```
Produção (Linux): `cd deploy && cp .env.exemplo .env && docker compose up -d --build` (não testado ainda).

## Parar / atualizar
Parar o worker não perde dados. Atualizar: subir a nova versão, rodar `python -m app.infra.migrar`, reiniciar `api` e `worker`.

## Se o motor parar
Sinais: faixa vermelha "MOTOR PARADO" no painel, `/api/v1/health` com `motor_ok=false`, `deploy/watchdog.sh` avisando.
1. `docker compose logs worker` (ou o log do processo). 2. Reiniciar o worker. 3. Se houver outro worker em espera,
ele assume sozinho em segundos (a trava de líder cai com a conexão). Os CT-e não se perdem: a ingestão é idempotente.

## Se a fonte (TTL) cair
O painel mostra faixa "Fonte com erro"; dados ficam como estavam. Ao voltar, o próximo ciclo recupera.

## Backup e restauração
`deploy/backup.sh` diário (cron). Mensalmente: `deploy/restore_test.sh` e registrar a saída em `docs/RESTAURACOES.log`.
Para restaurar de verdade: `createdb torre && pg_restore --no-owner -d torre arquivo.dump`, depois `python -m app.infra.migrar`.

## Auditoria
`GET /api/v1/admin/auditoria/verificar` (GESTOR+) ou `SELECT * FROM auditoria_verifica()`. Cadeia quebrada = tratar como
incidente de segurança. A manutenção horária do worker registra o resultado em `worker_heartbeat` (ciclo AUDITORIA).

## CI local
`tools/ci_local.sh` (ruff, mypy --strict no domínio, pytest com cobertura ≥ 80% no domínio; exige o banco de teste).
