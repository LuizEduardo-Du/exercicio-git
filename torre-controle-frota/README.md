# Torre de Controle da Frota

Veja `RESUMO.md` e `docs/PROMPT_V2_ANALISE_COMPLETA.md`.

## Fase 3 — GPS e paradas (DADOS AINDA FICTÍCIOS)
Rastreador simulado (9 cenários) → posições no PostGIS (particionadas) → detecção e classificação de paradas →
fases por geocerca → **cascata do lead time** → qualidade da baixa → multi-entrega e bitrem → mapa 100% local.

Novidades de uso: clique numa viagem do painel para ver mapa, cascata, paradas e linha do tempo; plantonistas classificam
paradas pendentes ali. API nova: `/viagens/{id}/cascata|timeline|posicoes`, `/paradas/{id}/classificar`, `/kpis/qualidade-baixa`,
`/kpis/cascata`, `/mapa/base`. Detalhes: `docs/adr/0013-*.md`.

**Não instalado:** mapa-base PMTiles da Bahia (`tools/gerar_pmtiles.md`). **Ainda `SO_TEMPO`:** ETA por simulação é a Fase 4.

## Fase 2 — Fundação (DADOS AINDA FICTÍCIOS)
PostgreSQL 16 + PostGIS, worker único com trava de líder, heartbeat, outbox + SSE com replay, RBAC (5 perfis),
CSRF, Argon2id, auditoria encadeada, partições de posição, backup/restauração testados, CI local.

```bash
tools/dev_db.sh start
cd backend && pip install -r requirements.txt
python -m app.infra.migrar && python -m app.infra.seed_demo
python -m app.worker.main &            # TORRE_CICLO_S=60 (padrão)
python -m uvicorn app.api.main:app_factory --factory --port 8000     # http://localhost:8000
cd .. && tools/ci_local.sh             # 89 testes (Fase 2 + 3)
```
Usuários fictícios: `visualizador/visu123`, `plantonista/plantao123`, `supervisor/super123`, `gestor/gestor123`,
`admin/admin123`, `tv/tv-sala-123` (dispositivo, somente leitura, só de 127.0.0.0/8).
Detalhes: `docs/RUNBOOK.md`, `docs/adr/0012-*.md`.

**Não testado:** Docker Compose e Caddy/HTTPS (sem Docker neste ambiente). **Adapter TTL real:** depende da Fase 0.
