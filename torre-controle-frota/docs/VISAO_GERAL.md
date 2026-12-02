# Visão geral — Torre de Controle da Frota

## Para que serve
Espelho quase em tempo real das viagens de transporte de produtos perigosos (Candeias/BA → Luís Eduardo Magalhães/BA, SLA de 48 h). Cada viagem
**abre sozinha** quando o CT-e é autorizado no TTL, e o sistema mostra **onde o tempo foi gasto** (pátio, direção, descanso, fiscalização, fila,
descarga), prevê a chegada simulando o relógio de jornada do motorista e **avisa o plantão** quando há risco de passar do prazo. A hipótese que
motivou o projeto: das 72–96 h que as viagens levam hoje, de 27 h a 66 h seriam tempo parado, não estrada (`docs/PROMPT_V2_ANALISE_COMPLETA.md`, Parte 1).
Princípio de justiça: descanso legal nunca é falha do motorista; espera é medida, não imputada.

## Estado por fase
| Fase | Entrega | Estado |
|---|---|---|
| 0 Descoberta | Dicionário de dados, vínculo CT-e→placa, linha de base | **Não feita** — depende de acesso ao TTL, rastreador e planilha |
| 1 Torre mínima | Abertura automática, conflitos, prazo, painel, 4 alertas, modo TV | Pronta (fonte fictícia) |
| 2 Fundação | PostgreSQL, worker com trava, SSE, RBAC, auditoria, backup | Pronta |
| 3 GPS e paradas | Posições, paradas, cascata, qualidade da baixa, multi-entrega, mapa local | Pronta (rastreador fictício; sem mapa-base de ruas) |
| 4 Motor de prazo | Jornada, ETA por simulação, incidentes, escalonamento, conformidade, emergência, parâmetros, backtest | Pronta, **gate não cumprido** (parâmetros legais sem validação; backtest sintético reprovado nas metas propostas) |
| 5 Plantão e gestão | Passagem/aceite de plantão, relatórios e KPIs (PDF/XLSX), admin de rotas, calculadora de SLA, contestação | **Não feita** |
| 6 Homologação | Operação paralela, calibração, manual final | **Não feita** |

Requisito por requisito: `docs/RASTREABILIDADE.md`. O que foi realmente testado: `docs/TESTES_REALIZADOS.md`.

## Arquitetura
```
 TTL (simulado) ─┐                                     ┌─ navegador (painel, SSE)
 Rastreador (sim)┴─► WORKER (1 líder) ─► PostgreSQL 16 + PostGIS ◄─ API (FastAPI: REST + SSE) ◄─ Caddy (HTTPS) ◄─┘
                      ingere → paradas → jornada → ETA → prazo → alertas → incidentes → escalonamento
                      grava tudo + outbox na MESMA transação; NOTIFY acorda a API
```
- **Worker** (um só ativo, trava por advisory lock; um segundo fica de reserva): ciclo de 60 s com heartbeat; manutenção horária (partições, auditoria).
- **API**: lê o banco, aplica ações humanas (uma transação por ação, serializada com o worker) e entrega eventos por SSE com replay (`Last-Event-ID`).
- **Banco**: viagens, documentos, paradas, posições (particionadas por mês), alertas, incidentes, auditoria encadeada, parâmetros versionados.
- **Domínio** (`backend/app/domain`) sem framework, com 99% de cobertura de testes.
- Decisões e desvios do prompt original: `docs/adr/0001…0014`.

## Os três eixos de uma viagem
Fase (documentada → em trânsito → no destino → entregue/cancelada) · Movimento (em movimento / parado / sem sinal) · Prazo (no prazo / em risco / atrasada, com histerese).

## O que é fictício e o que é real
Real: toda a lógica, o banco, a segurança, a interface. **Fictício**: TTL, rastreador, motoristas, veículos, coordenadas (linha reta de 813 km; a rota real é ~920 km), validades de MOPP/certificados,
conjunto do backtest. Para virar produção faltam os adapters reais e a Fase 0 (`docs/PENDENCIAS.md`).

## Limites conhecidos (resumo)
ETA e alertas ainda sem calibração com dados reais · relógio de jornada é indicador, não prova · plantão sem passagem/aceite · sem relatórios PDF/XLSX ·
sem notificação externa (e-mail/Teams) · mapa sem camada de ruas · sem teste de carga de produção · Windows não testado.

## Mapa da documentação
`INSTALACAO.md` (instalar) · `RUNBOOK.md` (operar) · `MANUAL_PLANTONISTA.md` (usar) · `SEGURANCA_E_LGPD.md` · `RASTREABILIDADE.md` · `TESTES_REALIZADOS.md` ·
`PENDENCIAS.md` (o que depende da empresa) · `PARAMETROS_LEGAIS.md` · `BACKTEST.md` · `adr/` (decisões) · `PROMPT_V2_ANALISE_COMPLETA.md` (especificação original).
