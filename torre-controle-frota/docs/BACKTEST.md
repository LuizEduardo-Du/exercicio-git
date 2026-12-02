# Backtest do motor (RF-25)

> **Dados SINTÉTICOS.** Este relatório valida a máquina de backtest. Os números NÃO calibram a operação real: isso exige viagens históricas reais anonimizadas (entregável da Fase 0).

Passo de simulação: 30 min · viagens: 48 · atrasadas (fora do prazo contratual): 3

| Métrica | Resultado | Meta **proposta** | Atende |
|---|---|---|---|
| Cobertura do `ATRASO_PROVAVEL` (atrasadas que foram avisadas) | 1.0 | ≥ 0.8 | ✔ |
| Precisão do `ATRASO_PROVAVEL` (avisos que de fato atrasaram) | 0.136 | ≥ 0.7 | ✘ |
| Antecedência do 1º aviso, mediana (h antes do prazo) | 37.5 (p25 37.5, mín. 37.5) | ≥ 8.0 h | ✔ |
| Alertas ATENÇÃO/CRÍTICO por viagem | 7.04 | ≤ 6.0 | ✘ |
| Erro do ETA P50 a 50% da viagem (MAE, h) | 3.77 | ≤ 3.0 h | ✘ |

Erro do ETA P50 (MAE / viés em horas; viés > 0 = o ETA prevê chegada mais tarde que a real):

| Ponto da viagem | MAE | Viés |
|---|---|---|
| 25% | 3.27 | -2.22 |
| 50% | 3.77 | 0.89 |
| 75% | 1.12 | -0.43 |

**Gate da Fase 4 (backtest): NÃO APROVADO.**

Como ler: com só 3 viagens atrasadas em 48, cobertura e antecedência são estatisticamente frágeis; a precisão baixa
mostra que `ATRASO_PROVAVEL` (ETA P50 > prazo) dispara em muitas viagens que depois recuperam o tempo. Antes de ligar escalonamento
em produção, calibre com viagens reais: candidatos são exigir o P80, exigir persistência por N ciclos, ou aplicar margem sobre o prazo.
Os alertas de parada fora de ponto autorizado e de direção contínua pesam no ruído: o conjunto sintético tem motoristas que
param fora de postos em 30% dos casos.

As metas acima são **propostas minhas** — o gate da Fase 4 exige que sejam definidas com você. O resultado é determinístico
(mesma entrada, mesma saída). Reproduzir: `python tools/backtest.py --passo 30`.
