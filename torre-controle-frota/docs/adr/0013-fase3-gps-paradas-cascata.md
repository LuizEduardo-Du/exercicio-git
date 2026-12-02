# ADR 0013 — Fase 3: GPS, paradas e cascata

Status: aceito

**Ingestão de posições.** Marca d'água por `recebido_em` (não por hora do equipamento) com 5 min de sobreposição e insert
idempotente `(veiculo, registrado_em, fonte)`. Cria a partição de cada mês das posições antes de inserir.

**Janela de processamento.** Cada ciclo relê, por viagem ativa, as posições desde a **âncora** = início da última parada
fechada (ou 12 h antes do CT-e). Assim uma parada cortada por lacuna de sinal volta a se unir quando o buffer chega. Se chega
posição com `registrado_em` anterior à âncora e `recebido_em` posterior ao último ciclo, a âncora recua para o início da
parada afetada e o trecho é reprocessado; `reconciliar` casa as detecções com as paradas existentes por sobreposição,
preservando id e classificação manual.

**Detecção.** Stay-point: posições dentro de `parada_raio_m` da âncora por ≥ `parada_min_minutos` com velocidade mediana
≈ 0. Só encerra após `saida_parada_posicoes` posições seguidas fora do raio (ruído isolado não conta).

**Classificação** (primeira que se aplicar vence): macro → local cadastrado → regra de jornada → PENDENTE. Parada em BASE vira
`ESPERA_ORIGEM` com categoria PENDENTE de propósito: é *medida* (cascata) mas não *imputada* nem usada para mover o prazo. O 1º descanso de
11 h é ORCADO; descanso excedente herda a categoria da espera justificada anterior (§10.2) ou fica PENDENTE.

**Cascata.** `[início do CT-e, fim]` é particionada em pátio / direção / orçado / extraordinário / não justificado /
pendente / fila no destino / descarga. A direção é o resíduo da janela saída→chegada, então a soma é exatamente o lead time
(teste de propriedade com Hypothesis). Paradas sobrepostas nunca contam a mesma hora duas vezes.

**Fases por GPS.** DOCUMENTADA→EM_TRANSITO por deslocamento confirmado (N posições); →NO_DESTINO pela geocerca do ÚLTIMO destino
(entregas intermediárias terminam quando o veículo sai). ENTREGUE continua sendo baixa manual; a diferença entre a entrada na
geocerca e a baixa é a *qualidade da baixa* (RF-24).

**Limites conhecidos.** ETA ainda é `SO_TEMPO` (simulação de jornada é Fase 4); o relógio de jornada é aproximado por
duração de parada; "plantão" na qualidade da baixa é aproximado pelo usuário que deu a baixa (o plantão entra na Fase 5);
PMTiles não instalado (`tools/gerar_pmtiles.md`).
