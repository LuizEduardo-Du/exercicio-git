# Rastreabilidade requisito → entrega → teste

Requisitos da §5 do prompt v2. "Entregue" = implementado e coberto por teste automatizado ou verificação manual indicada; **não** significa validado com dados reais.

| ID | Requisito | Estado | Observação | Testes |
|---|---|---|---|---|
| RF-01 | Ingestão periódica das fontes | **Parcial** | Mecanismo e janela idempotente prontos; só adapters FICTÍCIOS | test_fase2, test_fase3 |
| RF-02 | Abrir viagem ao autorizar o CT-e | **Entregue (fonte fictícia)** | Regras por tipo de CT-e; vínculo real depende da Fase 0 | test_ingestao |
| RF-03 | Prazo contratual e ajustado | **Entregue** |  | test_gps (unit), test_fase3 |
| RF-04 | ETA P50/P80, prazo e movimento | **Entregue** | Simulação de jornada; precisa calibração com dados reais | test_motor, BACKTEST |
| RF-05 | Alertas por regra em tempo real | **Entregue** | 21 de 22 regras (falta SLA_ABAIXO_DO_LEGAL); SSE; latência não medida | test_fase4, test_fase2 |
| RF-06 | ACK, tratativa, resolução, adiar | **Entregue** |  | test_fase4 |
| RF-07 | Escalonamento em cadeia | **Entregue** | Somente na tela; sem envio externo | test_motor, test_fase4 |
| RF-08 | Classificar paradas (auto e manual) | **Entregue** |  | test_gps, test_fase3 |
| RF-09 | Gestão de plantão com passagem e aceite | **PENDENTE (Fase 5)** | Só abrir/fechar plantão | test_fase4 |
| RF-10 | Encerrar viagem (geocerca/MDF-e/baixa) | **Parcial** | Geocerca e baixa manual; encerramento do MDF-e depende da Fase 0 | test_fase3 |
| RF-11 | Relatório analítico PDF/XLSX/CSV | **PENDENTE (Fase 5)** | Existem os KPIs /kpis/cascata e /kpis/qualidade-baixa | test_fase3 |
| RF-12 | Admin de rotas/SLAs/parâmetros com vigência | **Parcial** | Parâmetros com vigência e validação: sim; CRUD de rotas/locais: não | test_fase4 |
| RF-13 | Linha do tempo da viagem | **Entregue** |  | test_fase3 |
| RF-14 | Mapa offline | **Parcial** | Mapa local com corredor/locais/trilha; SEM mapa-base de ruas (PMTiles não gerado) | manual |
| RF-15 | Desvio de rota | **Entregue** | Buffer fixo de 5 km | test_fase4 |
| RF-16 | Notificação externa | **PENDENTE (Fase 6)** |  | — |
| RF-17 | Fila de conflitos | **Entregue** |  | test_ingestao, test_fase2 |
| RF-18 | Snapshot de parâmetros na abertura | **Entregue** |  | test_ingestao, test_fase4 |
| RF-19 | Cascata do lead time | **Entregue** |  | test_gps (propriedade), test_fase3 |
| RF-20 | Calculadora de SLA viável | **PENDENTE (Fase 5)** |  | — |
| RF-21 | Incidente por viagem | **Entregue** | INFO sozinho não abre incidente (ADR 0014) | test_motor, test_fase4 |
| RF-22 | Conformidade pré-viagem | **Entregue** | Lista final de itens deve ser validada pelo SSMA | test_motor, test_fase4 |
| RF-23 | Fluxo de emergência | **Entregue** | Som não ouvido; contatos são os padrão (193/192/191) até configurar | test_motor, test_fase4 |
| RF-24 | Qualidade da baixa | **Entregue** | Agrupa por cliente e usuário; por plantão só na Fase 5 | test_fase3 |
| RF-25 | Backtest do motor | **Entregue** | Dados SINTÉTICOS; metas propostas NÃO atendidas (gate aberto) | test_fase4, BACKTEST |
| RF-26 | Multi-entrega e composição veicular | **Entregue** |  | test_fase3 |
| RF-27 | Contestação (LGPD art. 20) | **PENDENTE (Fase 5)** |  | — |
| RF-28 | Heartbeat do motor e faixa | **Entregue** |  | test_fase2 |
| RF-29 | Carteira por plantonista | **PENDENTE (Fase 5)** |  | — |
| RF-30 | Macros do rastreador | **Entregue (se o fornecedor tiver macros)** | Depende da Fase 0 | test_fase3 |
| RF-31 | Modo TV | **Entregue** | Conta de dispositivo por rede; ver INSTALACAO §6 | test_fase2 |

Resumo: 21 entregues, 4 parciais, 6 pendentes de 31.

Requisitos não funcionais (§6) — verificados: lint/tipos/cobertura, confiabilidade (worker, fonte, backup), segurança básica. **Não medidos:** desempenho com 300 viagens, usabilidade com plantonistas reais, ASVS.
