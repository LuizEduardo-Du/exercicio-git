# Pendências (bloqueantes primeiro)

> Resumo para o supervisor: **sem as respostas 1–3 abaixo não há como ligar o TTL e o rastreador reais**; é isso que separa a demonstração da operação.
> Respostas e acessos devem ser levados à Fase 0 (`docs/PROMPT_V2_ANALISE_COMPLETA.md` §3 e §19).

> **Nova evidência (foto da Central de Controle):** o sistema atual já tem "Lançar carga" com viagem·lote, placas, motorista e rota, além de Frota, Rotas e
> centros de custo, Auditoria de Jornada e Violações de Condutores. Isso provavelmente responde parte das perguntas 1 e 2 e muda a Fase 0: o trabalho passa a ser
> **ler o hospedeiro** (somente leitura) e não montar tudo do zero. Veja `docs/INTEGRACAO_CENTRAL_DE_CONTROLE.md` §5 e §7.
> O painel geral roda num **notebook** (porta 8791). A Torre **não** deve rodar ali: precisa de servidor ligado 24 h (INTEGRACAO §0).

1. [BLOQUEANTE] Como o TTL liga o CT-e à placa e ao motorista? Qual campo guarda data/hora de autorização?
2. [BLOQUEANTE] A empresa emite e encerra MDF-e nas viagens intraestaduais?
3. [BLOQUEANTE] Qual o rastreador, frequência das posições, há macros?
4. Viagem com mais de um cliente/destino? Tanque compartimentado ou bitrem?
5. Quem definiu o SLA de 48 h? A convenção coletiva permite até 4 h extras?
6. Existe gerenciadora de risco com pontos de parada autorizados?
7. A planilha de gestão é o arquivo de trabalho diário? Onde fica?
8. Sistema operacional do servidor; Docker é permitido?
9. Quantos plantonistas por turno e como dividem as viagens?
10. Horas não justificadas entram na avaliação do motorista? (define fluxo de contestação)

## Fase 3 (GPS) — perguntas ao fornecedor do rastreador
- Frequência real das posições com o veículo andando e parado; atraso típico de entrega; se há **buffer** que descarrega em lote.
- O equipamento tem **teclado de macros** (refeição, descanso, fiscalização)? Quais códigos? (RF-30 depende disso.)
- Existe **botão de pânico** e como ele chega? (Fase 4.)
- Coordenadas reais de bases, clientes, postos fiscais e pontos de parada autorizados, e o **corredor oficial** de cada rota
  (os dados atuais são FICTÍCIOS e aproximados: a linha reta entre cidades dá ~813 km, não os ~920 km rodoviários).
- Valores reais de raio de geocerca por local e do tempo típico de descarga (hoje 500 m e "tudo no cliente = descarga").

## Fase 4 (motor de prazo) — para destravar o gate
- **Parâmetros legais** (`GET /api/v1/admin/parametros`): jurídico/RH precisa validar cada linha (`POST .../validar`). Confirmar também se a
  convenção coletiva permite até 4 h extras e se o fracionamento da pausa de 30 min segue válido.
- **Metas do backtest** (`docs/BACKTEST.md`): as de hoje são propostas minhas; defina antecedência mínima do aviso, precisão e ruído aceitáveis.
- **Viagens históricas reais anonimizadas** (com posições) para `data/backtest/` — o conjunto atual é sintético.
- **Lista final de conformidade pré-viagem** (SSMA) e contatos reais do plano de emergência (`CONTATOS_EMERGENCIA` em `parametro`).
- Quem recebe o escalonamento (nomes/telefones/e-mails) e por qual canal (Fase 6).
