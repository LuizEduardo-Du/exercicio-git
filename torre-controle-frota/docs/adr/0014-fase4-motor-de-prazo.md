# ADR 0014 — Fase 4: motor de prazo, incidentes e emergência

Status: aceito

**Parâmetros na tabela.** Todas as regras numéricas (inclusive as legais) vêm de `parametro`, versionadas por vigência: um novo valor
fecha a vigência anterior e abre outra (nunca sobrescreve). Parâmetro legal alterado volta a exigir `validado_por`. Enquanto houver
parâmetro legal sem validação, o painel mostra a faixa "parâmetro legal NÃO validado" e `/dashboard/resumo` lista as chaves
(gate da Fase 4). `Snapshot.versao_regras` registra a versão do conjunto na abertura da viagem.

**Relógio de jornada** (`domain/jornada.py`): reproduz a viagem a partir das paradas classificadas e dos trechos em movimento.
Espera conta como trabalho (ADI 5322); pausa/refeição não; 11 h contínuas zeram. Sem chegada à base conhecida pelo GPS a jornada
inicial é estimada (1 h) e marcada **incerta**. Parada longa depois de jornada cheia é tratada como descanso em andamento.
É indicador operacional; a prova é o tacógrafo.

**ETA** (`domain/eta.py`): simulação determinística minuto a minuto que insere pausa, refeição e descanso quando a regra exige.
P50 usa a velocidade média da própria viagem (se houver amostra) ou da rota; P80 usa a velocidade P20. `degrau_previsto` = a simulação
exige mais descansos de 11 h do que o orçamento da rota ainda comporta. Sem GPS utilizável (ou sinal defasado) cai para o ETA por tempo.
Chegada à geocerca fixa a situação do prazo em definitivo.

**Alertas.** Todas as regras da §10.7 existem, exceto `SLA_ABAIXO_DO_LEGAL` (depende da calculadora de SLA, Fase 5).
Um aberto por (regra, escopo); adiar (máx. `ADIAMENTO_MAX_H`) volta a ABERTO ao vencer; tratativas com resultado
(ACIONAVEL / FALSO_POSITIVO / SEM_ACAO_NECESSARIA) alimentam a taxa acionável do relatório semanal (Fase 5).

**Incidentes.** Alertas ≥ ATENÇÃO de uma viagem ligam-se ao incidente aberto dela (alertas INFO só se juntam a um incidente já aberto —
desvio do texto "todo alerta": evita um incidente por `INICIO_ACOMPANHAMENTO`). ACK no incidente reconhece todos os alertas abertos;
o incidente fecha sozinho quando não resta alerta. Emergência tem incidente próprio do tipo EMERGENCIA.

**Escalonamento.** CRÍTICO sem ACK sobe na cadeia (`regra_alerta.escalonamento`, padrão SUPERVISOR → GESTOR a cada 15 min). Sem plantão
aberto sobe ao primeiro nível na hora; emergência sobe até o fim. Só há notificação na tela: o envio externo é a Fase 6 (RF-16).

**Emergência.** Macro `PANICO` do rastreador ou registro manual criam o alerta com ONU, classe de risco, produto, contatos e posição;
a macro tratada é lembrada para não reabrir. Painel: faixa no topo com cronômetro e som contínuo (WebAudio, o usuário liga o som uma vez)
até o ACK.

**Saúde do sistema.** `FONTE_DEFASADA` é avaliada no ciclo do worker (por fonte). `MOTOR_PARADO` é avaliada pela API (um worker morto não
avisa que morreu), em tarefa própria; gera `sistema.motor_parado` na outbox.

**Backtest.** `app/backtest` reexecuta a MESMA `Torre` ciclo a ciclo com relógio simulado. O conjunto incluído é sintético
(máquina de estados independente do motor); ver `docs/BACKTEST.md` — **gate não aprovado**.

**Limites:** plantão só abre/fecha (passagem, aceite e carteira = Fase 5); cálculo de velocidade e limites são aproximações a calibrar;
desvio de rota usa buffer fixo de 5 km; a conformidade só olha os itens MOPP/CIV/CIPP/CRLV (lista final é do SSMA).
