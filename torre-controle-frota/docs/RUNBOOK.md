# Runbook de operação

Comandos de Docker rodam em `torre-controle-frota/deploy/`. Instalação: `INSTALACAO.md`.

## Rotina
| Quando | O quê |
|---|---|
| Todo dia (automático) | `./backup_docker.sh` no cron; `watchdog.sh` a cada 2 min |
| Toda semana | Olhar `docker compose ps`, espaço em disco (`df -h`, `docker system df`) e `GET /api/v1/admin/auditoria/verificar` (cadeia íntegra) |
| Todo mês | `./backup_docker.sh --testar` e anotar a data/resultado em `docs/RESTAURACOES.log`; copiar backups para fora do servidor |
| Ao mudar a norma/convenção | Validar parâmetros legais (`/api/v1/admin/parametros`) — valor novo = nova vigência |

## Subir, parar, ver logs
```bash
docker compose up -d            # sobe (aplica migrações novas sozinho)
docker compose stop             # para sem perder dados
docker compose logs -f worker   # ou api, db, proxy
docker compose restart worker
docker compose down -v          # CUIDADO: apaga o banco (só para recomeçar a demonstração)
```
Sem Docker: `systemctl status|restart torre-api torre-worker`, `journalctl -u torre-worker -f`. Manualmente:
`cd /opt/torre/backend && set -a && . ../torre.env && set +a && ../venv/bin/python -m app.worker.main` (e `-m uvicorn app.api.main:app_factory --factory --port 8000`).

## Se o motor parar
Sinais: faixa vermelha "MOTOR PARADO", `/api/v1/health` com `motor_ok=false`, aviso do watchdog, alerta crítico `MOTOR_PARADO` (gerado pela API).
1. `docker compose logs --tail 100 worker` — procure `ciclo falhou`. 2. `docker compose restart worker`.
3. Se subir um segundo worker, ele fica de reserva e assume sozinho se o líder cair (trava de líder no PostgreSQL).
Nenhum CT-e se perde: a ingestão é idempotente e relê a janela ao voltar.

## Se uma fonte (TTL/rastreador) cair
Faixa "Fonte ... com erro" e alerta `FONTE_DEFASADA` (atenção após 10 min, crítico após 30). Os dados ficam como estavam e o painel marca os veículos
"sem sinal" conforme o caso. Ao voltar, o próximo ciclo recupera sozinho (posições antigas são reprocessadas).

## Se o banco não subir / disco cheio
`docker compose logs db`. Disco cheio: apague backups antigos e `docker system prune`; as posições têm retenção de 180 dias (partições antigas são
descartadas pela manutenção horária). Em último caso: restaurar o último backup (INSTALACAO §8).

## Conflitos em massa
Se centenas de CT-es caírem na fila de conflitos (ex.: rota nova não cadastrada), resolva a causa (cadastrar rota/vínculo) e use "Descartar" só com motivo
claro — descartar não apaga o documento, só encerra o conflito.

## Alterar parâmetros
`GET /api/v1/admin/parametros` (GESTOR+) lista; `POST /api/v1/admin/parametros` (ADMIN) cria nova vigência (o valor antigo fica no histórico);
`POST /api/v1/admin/parametros/{chave}/validar` (GESTOR+) registra a validação do jurídico/RH. Viagens em andamento mantêm o snapshot em que começaram.

## Usuários
`docker compose exec api python -m app.infra.usuarios_cli listar | criar-admin | trocar-senha | desativar` (INSTALACAO §6).

## Backtest
`python tools/backtest.py` (ou `POST /api/v1/admin/backtest`, GESTOR+) reexecuta o motor sobre `data/backtest/` e atualiza `docs/BACKTEST.md`.
