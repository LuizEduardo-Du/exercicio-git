# Torre de Controle da Frota — Resumo (100 linhas)

## Visão geral
1. Sistema local que espelha viagens quase em tempo real.
2. Empresa: transporte rodoviário de produtos perigosos, Bahia.
3. Rota de referência: Candeias/BA → Luís Eduardo Magalhães/BA (~920 km).
4. SLA esperado: 48 h a partir da autorização do CT-e.
5. Realidade: viagens levam 72–96 h.
6. Gatilho: CT-e autorizado no TTL abre a viagem sozinho.
7. Missão nº 1: mostrar ONDE o tempo é gasto (medir antes de prever).
8. Missão nº 2: alertar plantonistas quando houver risco de atraso.
9. Documento-base: Prompt v2 (substitui v1), datado de 01/12/2026.
10. Trabalho em fases, com paradas de validação (gates).

## Hipótese central
11. Física da rota: ~30–33 h (duas jornadas) ou ~45 h (com 2º descanso).
12. Observado: 72–96 h → 27 h a 66 h seriam tempo parado.
13. Culpados prováveis: pátio de origem, paradas sem motivo, fila/descarga.
14. Outro suspeito: baixa manual registrada tarde.
15. "Degrau de 11 h": quando a direção não cabe em 2 jornadas.
16. Espera no carregamento consome jornada e pode empurrar ao degrau.
17. Ganho mede-se contra o mesmo período do ano anterior (safra).
18. Fase 0 testa a hipótese com dados reais.

## Seis correções críticas v1 → v2
19. Descanso de 11 h é CONTÍNUO (ADI 5322); espera conta como jornada.
20. Estados em 3 eixos: fase, movimento, situação do prazo.
21. Sem contagem dupla: descanso orçado ≠ justificado.
22. CT-e não traz placa (leiaute 3.00): vínculo via MDF-e/TTL.
23. Nenhum CT-e se perde: vai para viagem ou fila de conflitos.
24. Alertas por condição, com histerese, reabertura e incidentes.
25. CPF com HMAC (não hash simples).
26. Mapa offline com PMTiles; planilha nunca movida/travada.
27. Snapshot de parâmetros na abertura da viagem.

## Princípio de justiça operacional
28. Categorias de tempo: orçado, extraordinário justificado,
29. não justificado e pendente.
30. Descanso legal nunca é falha do motorista.
31. Sistema nunca sugere encurtar descanso.
32. Sem ranking de velocidade na tela de sala.
33. Contestação de classificação (LGPD art. 20).

## Gatilho e regras de CT-e
34. Relógio do SLA = data/hora de autorização do CT-e.
35. Normal: abre/vincula; vale o primeiro autorizado.
36. Complementar: só vincula. Substituto: herda a viagem.
37. Contingência: usa autorização ou emissão (inicio_estimado).
38. Cancelado sem movimento → CANCELADA; com movimento → conflito crítico.
39. Fuso America/Bahia (UTC−3).

## Fontes (somente leitura)
40. TTL (CT-e/MDF-e), rastreador, planilha de frota, MDF-e.
41. Vínculo CT-e→veículo: TTL interno > MDF-e > planilha (sugestão).
42. Sem vínculo → conflito CTE_SEM_VEICULO (crítico).
43. Matriz de precedência por atributo (docs/MATRIZ_PRECEDENCIA.md).

## Requisitos (31 RFs)
44. RF-02 abrir viagem automaticamente; RF-17 fila de conflitos.
45. RF-03 prazo contratual e ajustado; RF-18 snapshot.
46. RF-04 ETA P50/P80; RF-05/06 alertas, ACK e tratamento.
47. RF-07 escalonamento; RF-08 classificação de paradas.
48. RF-19 cascata do lead time; RF-20 calculadora de SLA viável.
49. RF-21 incidente por viagem; RF-22 conformidade (MOPP, CIV/CIPP).
50. RF-23 emergência; RF-24 qualidade da baixa; RF-25 backtest.
51. RF-28 heartbeat do motor; RF-31 modo TV.
52. Prioridade MoSCoW; cada RF com critério de aceite testável.

## Arquitetura
53. Monólito modular (hexagonal) com 4 processos:
54. worker (único, advisory lock), API FastAPI, PostgreSQL+PostGIS, Caddy.
55. Outbox + LISTEN/NOTIFY → SSE com replay por Last-Event-ID.
56. Campos calculados em viagem_calculo (worker); viagem = edição humana.
57. Posições particionadas por mês (~430 mil linhas/dia).
58. Stack: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic.
59. Testes: pytest, Hypothesis, time-machine; ruff, mypy --strict.
60. Docker Compose; alternativa Windows via NSSM.

## Modelo de dados
61. ~30 tabelas; DDL em backend/migrations/sql/0001_modelo_inicial.sql.
62. Tabela parametro versionada, com vigência e validação jurídica.
63. Regras de negócio numéricas nunca no código.
64. Auditoria encadeada por hash.

## Motor de prazo
65. Ciclo: paradas → jornada → ETA → prazo → alertas.
66. ETA por simulação do relógio de jornada (P50/P80).
67. Paradas por stay-point (raio + tempo, com histerese).
68. 22 regras de alerta com ciclo de vida.
69. Calculadora de SLA: bloqueia SLA abaixo do mínimo legal.

## Parâmetros legais iniciais (validar com jurídico)
70. Direção contínua máx. 330 min; pausa 30 min a cada 360.
71. Descanso 11 h contínuas; jornada 8 h; extras até 2 h.
72. Refeição 1 h; tempo de espera conta jornada.
73. Descanso semanal: a validar.

## Segurança e LGPD
74. Login, RBAC, Argon2id, cookie de sessão, CSRF, HTTPS interno.
75. Conta de dispositivo somente leitura para a TV.
76. Base legal por finalidade, RIPD, retenção por partição.
77. Nenhuma sanção baseada só em dado do sistema.

## Fases e gates
78. Fase 0 Descoberta: dicionário, vínculo, linha de base, hipótese.
79. Fase 1 Torre Mínima: só TTL, 4 alertas, painel, modo TV.
80. Fase 2 Fundação: RBAC, auditoria, SSE, backup, heartbeat.
81. Fase 3 GPS e paradas: cascata, geocercas, mapa offline.
82. Fase 4 Motor: ETA por simulação, incidentes, backtest.
83. Fase 5 Plantão e gestão: relatórios, admin, SLA, contestação.
84. Fase 6 Homologação: 100% das viagens no painel; alertas críticos com ACK.
85. Sprints de 1 semana; Conventional Commits; DoD com cobertura ≥ 80%.

## KPIs
86. OTD contratual e ajustado; lead time P50/P80/P90.
87. Cascata (pátio, direção, descanso, paradas, fila, descarga).
88. Antecedência do aviso, taxa de ruído, erro do ETA.

## Perguntas bloqueantes à empresa
89. Como o TTL liga CT-e → placa/motorista? Campo da autorização?
90. Há MDF-e em viagens intraestaduais? Quando encerra?
91. Qual rastreador, frequência e macros?
92. Demais (SLA de 48 h, SO do servidor, plantonistas): docs/PENDENCIAS.md.

## Estado deste repositório
93. Estrutura de pastas criada conforme §7.3.
94. DDL do modelo de dados extraído do prompt (não testado aqui).
95. ADRs 0001–0010 criados como rascunho.
96. PENDENCIAS.md e PARAMETROS_LEGAIS.md prontos.
97. Docker Compose é apenas esqueleto (só o banco).
98. Fase 0 NÃO executada: depende de acesso a TTL, rastreador e planilha.
99. Próximo passo: fornecer as fontes e responder as 3 perguntas bloqueantes.
100. Sem validação do usuário, não se inicia a Fase 1.
