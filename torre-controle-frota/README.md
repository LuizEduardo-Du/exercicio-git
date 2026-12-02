# Torre de Controle da Frota

Espelho quase em tempo real das viagens de produtos perigosos: abre a viagem sozinha quando o CT-e é autorizado, mostra **onde o tempo foi
gasto** e avisa o plantão quando há risco de passar do prazo.

> **Estado atual: versão de demonstração/homologação com dados FICTÍCIOS.** Funciona de ponta a ponta, mas o TTL e o rastreador são simulados, os
> parâmetros legais ainda não foram validados pelo jurídico e o backtest (sintético) não atinge as metas propostas. Não usar para decisões reais.
> Veja `docs/VISAO_GERAL.md`.

## Para o supervisor que vai instalar
1. Leia `docs/INSTALACAO.md` (§1 explica o que é e o que não é esta versão).
2. Instale com Docker (`deploy/`): `cp .env.exemplo .env` → editar senhas → `docker compose up -d --build`. Alternativa sem Docker: `deploy/instalar_sem_docker.sh`.
3. **Troque as senhas de demonstração** (INSTALACAO §6) antes de liberar o acesso.
4. Agende backup e watchdog (INSTALACAO §8–9).

## Documentação
| Documento | Para quê |
|---|---|
| `docs/VISAO_GERAL.md` | O que é, arquitetura, estado por fase, limites |
| `docs/INTEGRACAO_CENTRAL_DE_CONTROLE.md` | **Como a Torre entra como opção dentro da Central de Controle** (menu, login único, tema, proxy, dados, atalho de rede) |
| `docs/INSTALACAO.md` | Instalar, proteger, fazer backup, atualizar, resolver problemas |
| `docs/RUNBOOK.md` | Operação do dia a dia e o que fazer quando algo para |
| `docs/MANUAL_PLANTONISTA.md` | Uso do painel (1 página) |
| `docs/SEGURANCA_E_LGPD.md` | Controles existentes e lacunas |
| `docs/TESTES_REALIZADOS.md` | O que foi testado e, principalmente, o que **não** foi |
| `docs/RASTREABILIDADE.md` | Cada requisito: entregue, parcial ou pendente |
| `docs/PENDENCIAS.md` | O que depende da empresa para sair da demonstração |
| `docs/PARAMETROS_LEGAIS.md`, `docs/BACKTEST.md` | Parâmetros a validar; resultado do backtest |
| `docs/adr/` | Decisões de arquitetura (0001–0014) |
| `docs/PROMPT_V2_ANALISE_COMPLETA.md` | Especificação original completa |

## Desenvolvimento
```bash
tools/dev_db.sh start                       # PostgreSQL 16 + PostGIS de desenvolvimento (porta 5433)
cd backend && pip install -r requirements-dev.txt
python -m app.infra.migrar && python -m app.infra.seed_demo
python -m app.worker.main &                 # e: python -m uvicorn app.api.main:app_factory --factory --port 8000
cd .. && tools/ci_local.sh                  # lint + tipos + 142 testes
```
Entrar na demonstração (senhas públicas, troque em qualquer servidor): `plantonista/plantao123`, `supervisor/super123`, `gestor/gestor123`, `admin/admin123`.

## Estrutura
`backend/` (API, worker, domínio, migrações, testes) · `frontend/` (painel + MapLibre local) · `deploy/` (Docker, Caddy, scripts) · `tools/` · `data/` · `docs/`.
