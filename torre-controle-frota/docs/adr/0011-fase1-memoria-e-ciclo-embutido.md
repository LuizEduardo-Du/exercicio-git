# ADR 0011 — Fase 1: repositório em memória e ciclo embutido na API

Status: SUBSTITUÍDO pela Fase 2 (ADR 0012)
Contexto: a Fase 1 roda só com dados fictícios, sem PostgreSQL disponível no ambiente de desenvolvimento.
Decisão: repositório em memória (`RepoMemoria`) e ciclo de cálculo como tarefa asyncio dentro da API.
Consequências: reiniciar perde o estado; não há worker separado, trava de líder, outbox nem SSE (o painel faz polling de 30 s).
Na Fase 2 o repositório passa a usar o modelo de `migrations/sql/0001_modelo_inicial.sql` e o ciclo vai para o worker dedicado (ADR 0001/0008).
