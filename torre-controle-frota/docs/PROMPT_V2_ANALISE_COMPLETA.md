# Torre de Controle da Frota — Análise crítica e Prompt v2

02/12/2026

Este arquivo tem duas partes:

- **Parte 1 — Análise crítica e evolução (v1 → v2):** o que está errado ou faltando no prompt v1, onde provavelmente está o atraso, as ideias novas e o roadmap.
- **Parte 2 — Prompt v2 completo:** o prompt para colar no Claude Code. Ele substitui o v1. Pode colar o arquivo inteiro (a Parte 1 serve de contexto) ou só a Parte 2.

---

## Parte 1 — Análise crítica e evolução (v1 → v2)

### Veredito

O v1 é uma base sólida: normas mapeadas, requisitos com critério de aceite, modelo de dados e fases com parada de validação. Mas tem seis problemas que, sem correção antes da Fase 1, viram retrabalho caro ou risco jurídico.

1. **O parâmetro de descanso diário está desatualizado.** O STF derrubou o fracionamento das 11 h na ADI 5322, e o tempo de espera passou a contar como jornada.
2. **A máquina de estados mistura três coisas:** a fase da viagem, o movimento do caminhão e a situação do prazo. Um caminhão parado *e* atrasado não cabe nela.
3. **O descanso legal é contado duas vezes.** O SLA de 48 h já embute os descansos; descontá-los de novo como "justificados" esconde atraso.
4. **O CT-e não traz a placa.** Desde o leiaute 3.00, veículo e motorista ficam no MDF-e. O vínculo CT-e → caminhão precisa ser descoberto na Fase 0.
5. **Uma viagem esquecida aberta bloqueia a próxima.** O índice único por veículo faz o novo CT-e falhar em silêncio, o que quebra a meta de 100% das viagens no painel.
6. **O atraso provavelmente não está na estrada.** A conta física da rota dá de 30 h a 45 h; as viagens levam de 72 h a 96 h. O produto precisa mostrar onde o tempo parado se acumula, não só prever ETA.

A v2 do prompt (Parte 2) corrige esses pontos, fecha as lacunas técnicas listadas adiante e incorpora as ideias novas.

### Achados críticos — corrigir antes de construir

São dez pontos em que o v1, se seguido à risca, produz um sistema errado, injusto com o motorista ou frágil juridicamente.

| # | Problema no v1 | Por que importa | Correção na v2 |
|---|---|---|---|
| C1 | Descanso diário de "11 h com primeiro bloco de 8 h" (§10.3) | O STF, na ADI 5322, declarou inconstitucional o fracionamento do descanso e a exclusão do tempo de espera da jornada. O motor marcaria como legal um descanso que não é. | 11 h contínuas como padrão; tempo de espera conta na jornada; cada parâmetro legal com campo de fundamento e validação do jurídico antes da Fase 4. |
| C2 | Status único com `EM_RISCO`, `ATRASADA` e `PARADA` (§9) | Caminhão parado e atrasado não tem estado; não existe transição de `EM_RISCO` para `PARADA`; o risco oscila e gera eventos falsos. | Três eixos independentes: fase (ciclo de vida), movimento (em movimento, parado, sem sinal) e prazo (no prazo, em risco, atrasada). |
| C3 | Descanso legal "descontado do atraso imputável" (§2, RF-08) | O SLA de 48 h já embute os descansos. Descontar de novo conta duas vezes e esconde atraso real. | Separar tempo orçado (já dentro do SLA) de tempo extraordinário justificado (fiscalização, fila no cliente, pane, clima). Só o extraordinário gera prazo ajustado. |
| C4 | CT-e como fonte de placa e motorista (§3) | Desde o leiaute 3.00 o CT-e não tem grupo de veículo, que foi para o MDF-e. Sem esse vínculo a viagem não abre. | A Fase 0 descobre a ponte (tabela interna do TTL ou MDF-e). O MDF-e vira fonte secundária, e o encerramento dele serve de evidência de chegada. |
| C5 | Índice único de viagem ativa por veículo (§8) | Se a viagem anterior não teve baixa, o insert do novo CT-e falha e a viagem some. Quebra o aceite de 100% das viagens no painel. | Nenhum CT-e é descartado: a anterior fecha como "chegada presumida" ou o caso vai para uma fila de conflito com alerta crítico. |
| C6 | Dedup por `chave_dedup` única para sempre (§10.4) | A "janela" não é definida; alerta resolvido não reabre; a subida de ATENÇÃO para CRÍTICO vira outro alerta. | Alerta por condição: um aberto por (regra, viagem); a severidade sobe no mesmo registro; histerese para fechar; reabre se a condição voltar. |
| C7 | CPF guardado como hash e "exibido mascarado" (§8, §12) | O CPF tem cerca de 10⁹ combinações válidas: um hash simples é revertido em minutos. E não se mascara o que não se guarda. | HMAC-SHA256 com chave fora do banco, mais os 2 últimos dígitos em coluna própria. |
| C8 | Mapa com tiles do OSM e "sem internet externa" (§5, §15) | Contradição: tiles do OSM vêm da internet. Sem rede, o mapa some justamente quando a sala mais precisa. | Arquivo PMTiles da Bahia servido pelo próprio Caddy; o mapa funciona offline. |
| C9 | Planilha "movida para processados/" (§14) | Se a planilha é o arquivo vivo da equipe numa pasta de rede, movê-la quebra o trabalho de quem a usa. | Nunca mover nem travar: copiar um snapshot, processar a cópia e registrar o hash. |
| C10 | Parâmetros editáveis recalculam o passado (§8, RF-12) | Mudar o SLA de uma rota altera o OTD de viagens já encerradas. A auditoria e a justiça com o motorista ficam comprometidas. | Snapshot dos parâmetros na abertura da viagem (SLA, tolerância, versão das regras). |

### Achados importantes — técnicos e de operação

Nenhum destes derruba o projeto, mas cada um vira bug em produção ou retrabalho se ficar para depois.

| Tema | Problema | Correção na v2 |
|---|---|---|
| Tempo real (SSE) | O navegador não manda cabeçalho `Authorization` em SSE; o worker é outro processo e não tem canal até a API; proxy reverso bufferiza o stream. | Cookie de sessão no SSE; Postgres `LISTEN/NOTIFY` com tabela outbox; `Last-Event-ID` para repor eventos perdidos; proxy sem buffer. |
| Concorrência | O worker atualiza a viagem a cada 60 s e incrementa `version`: o plantonista sempre perde no controle otimista. | Campos calculados em tabela própria; `version` só nos campos que pessoas editam. |
| Agendador | APScheduler dentro da API com vários workers executa cada job em duplicidade. | Um processo worker dedicado, com trava de líder por advisory lock do Postgres. |
| Ingestão do TTL | Marca d'água só por data perde registros que chegam atrasados (contingência, commit tardio). | Janela de sobreposição (relê os últimos N minutos) e upsert idempotente pela chave de acesso. |
| Tipos de CT-e | CT-e complementar não deve abrir viagem; o substituto herda a viagem do original; contingência tem horários próprios. | Regra explícita por tipo, mapeada na Fase 0. |
| Cancelamento tardio | CT-e cancelado com o caminhão já rodando. Cancelar a viagem automaticamente apaga um caminhão real do painel. | Se já houve movimento, nada é cancelado sozinho: alerta crítico para decisão humana. |
| Multi-entrega e composição | A rota tem um destino e a carreta é um campo. Tanque compartimentado entrega em vários clientes; bitrem tem dois reboques. | Entidade `entrega` (N por viagem) e composição veicular (cavalo + até 3 reboques, como no MDF-e). |
| Ruído de GPS | Um único ponto acima de 10 km/h dispara `EM_TRANSITO`; posições chegam fora de ordem quando o rastreador descarrega o buffer. | Detecção de parada por raio + tempo, com histerese; reprocessar a janela quando chega posição antiga. |
| Volume de posições | 300 veículos com 1 posição por minuto geram cerca de 430 mil linhas por dia, 78 milhões em 180 dias. | Tabela `posicao` particionada por mês; retenção LGPD vira descarte de partição. |
| Modo TV | Tela da sala com token de 15 minutos desloga sozinha. | Conta de dispositivo só de leitura, restrita por IP, com sessão longa. |
| Quem vigia a torre | Se o worker parar, o painel mostra dados velhos como se fossem atuais. | Heartbeat do worker, faixa vermelha "motor parado há X min" e watchdog externo. |
| Escalonamento | O supervisor também não responde, ou não há plantão aberto. | Cadeia de níveis configurável; alerta sem plantão aberto escala na hora. |
| LGPD art. 20 | "Horas não justificadas" usadas para avaliar motorista são decisão automatizada sobre perfil profissional, e o titular pode pedir revisão. | Fluxo de contestação; nenhuma sanção baseada só no dado do sistema. |
| Geoprocessamento | Geocercas, corredor, distância restante e pontos autorizados calculados em Python ficam lentos e imprecisos. | PostGIS no Postgres 16. |
| Servidor Windows | WeasyPrint depende de GTK; Docker no Windows Server exige WSL2 ou Hyper-V. | Perguntar o sistema operacional na Fase 0; PDF com ReportLab no roteiro sem Docker. |
| Inconsistências do texto | §1 manda ver as telas na "seção 14" (é a 15); a pasta cita `tpl.py` e o sistema é TTL; `ingestao_rejeitados`, staging e pontos autorizados são citados mas não modelados; `fator_sinuosidade` e geocerca de origem não têm coluna; várias tabelas sem `created_at`. | Corrigido na v2. |

### Diagnóstico do negócio — onde está o atraso

A conta física da rota mostra que de 27 h a 66 h das viagens de 3–4 dias não são direção nem descanso legal. A torre precisa medir essas horas, e a Fase 0 precisa confirmar a hipótese com dados.

Premissas: Candeias → LEM tem cerca de 920 km (Salvador → LEM dá 953 km, e Candeias fica a 46 km de Salvador, no mesmo eixo). Jornada de 8 h + 2 h extras, descanso de 11 h contínuas, pausa de 30 min a cada 6 h de direção e 1 h de refeição. São estimativas de ordem de grandeza, a validar com a velocidade real do histórico.

| Cenário | Velocidade média | Jornadas | Descansos de 11 h | Lead time físico |
|---|---|---|---|---|
| A — favorável | 60 km/h | 2 | 1 | ≈ 30 h |
| B — conservador | 50 km/h | 2, no limite | 1 | ≈ 33 h |
| C — com 4 h de espera no carregamento | 50 km/h | 3 | 2 | ≈ 45 h |
| Observado hoje | — | — | — | 72–96 h |

**O degrau de 11 h.** Quando a direção não cabe em duas jornadas, entra um segundo descanso de 11 h e o lead time salta de ~33 h para ~45 h. Como o tempo de espera agora conta como jornada, cada hora parada no carregamento consome jornada do motorista e pode empurrar a viagem para o degrau.

**O que isso significa para o produto:**

- O ganho está em reduzir tempo parado (pátio de origem após o CT-e, paradas sem motivo, fila e descarga no destino), não em fazer o caminhão andar mais rápido.
- O SLA de 48 h é viável, mas com folga de só ~3 h no cenário C. Rotas com SLA perto do degrau precisam de alerta próprio.
- Parte dos 3–4 dias pode ser artefato de dado: baixa manual feita tarde infla o lead time. Comparar geocerca com baixa é a primeira verificação.
- A safra no oeste baiano mexe nas filas de LEM. Medir o ganho do projeto exige comparar com o mesmo período do ano anterior, não com o mês anterior.

### Ideias novas, por valor e esforço

Todas entram na v2: as seis primeiras como obrigatórias entre as Fases 1 e 5; as demais com critério de entrada definido pela Fase 0.

| Quadrante | Ideias |
|---|---|
| **Ganhos rápidos** (alto valor, baixo esforço) | 1 Cascata do lead time · 2 Calculadora de SLA viável · 3 Incidente por viagem · 4 Conformidade pré-viagem · 5 Fluxo de emergência · 6 Qualidade da baixa |
| **Projetos estratégicos** (alto valor, esforço médio ou alto) | 7 Backtest do motor de alertas · 8 ETA por simulação de jornada · 9 Macros e canal do motorista · 10 Giro do ativo (fase futura) |
| **Complementos baratos** | 11 Carteira por plantonista · 12 Ganho com controle de sazonalidade |
| **Complementos com mais esforço** | 13 Parada proativa · 14 Corredor aprendido |

**Ganhos rápidos**

1. **Cascata do lead time.** Cada viagem decomposta em pátio de origem após o CT-e, direção, descanso orçado, paradas extraordinárias por motivo, fila no destino e descarga. Mostra onde estão as horas a mais.
2. **Calculadora de SLA viável.** Por rota, calcula o lead time mínimo legal e o degrau de jornada. Marca SLA abaixo do legal (pressão insegura sobre o motorista) ou frouxo demais.
3. **Incidente por viagem e orçamento de alertas.** Alertas da mesma viagem viram um incidente só. Mede-se a taxa de alertas que geraram ação; regra com taxa baixa é revista.
4. **Conformidade pré-viagem.** No gatilho, checa a validade do MOPP do motorista e dos certificados do tanque. Vencido vira alerta crítico. A lista final é validada pelo SSMA.
5. **Fluxo de emergência.** Botão de pânico do rastreador ou registro manual abre incidente com número ONU, classe de risco, contatos do plano de emergência e cronômetro.
6. **Qualidade da baixa.** Compara entrada na geocerca com a baixa manual. Baixa atrasada infla o lead time e pode explicar parte dos 3–4 dias.

**Projetos estratégicos**

7. **Backtest do motor de alertas.** Roda o motor sobre viagens históricas antes do go-live. Mede quantas horas antes o alerta de atraso teria avisado e quanto seria ruído. Calibra limites com dado, não com palpite.
8. **ETA por simulação de jornada.** Em vez de distância ÷ velocidade + descansos, simula o relógio do motorista (direção contínua, jornada do dia, tempo de espera) e encontra o degrau. Devolve P50 e P80.
9. **Macros do rastreador e canal do motorista.** Se o rastreador tem teclado de macros (refeição, descanso, fiscalização), a parada já chega classificada. Sem macros, mensagem ao motorista só com veículo parado e ignição desligada.
10. **Giro do ativo.** Medir o ciclo completo: ida, descarga, retorno e espera da próxima carga. É onde está a produtividade da frota. Fase futura.

**Complementos**

11. **Carteira por plantonista.** Viagens ativas divididas por plantonista; a passagem de plantão exige aceite de quem assume.
12. **Ganho com controle de sazonalidade.** Comparar com o mesmo período do ano anterior ou entre rotas.
13. **Parada proativa.** Perto de 5 h de direção, sugerir o próximo ponto autorizado ao alcance. Une segurança viária e produtividade.
14. **Corredor aprendido.** Linha da rota construída a partir das viagens históricas; distância restante por projeção na linha; desvio de rota sai junto.

### Roadmap revisado

A Torre Mínima chega na Fase 1, antes do GPS e do motor completo. A mudança principal em relação ao v1: a Fase 1 entrega uma torre útil só com o TTL, e a fundação robusta vem logo depois, sem adiar o primeiro valor. Os gates são as paradas de validação com você.

| Fase | Entrega | Gate ao final |
|---|---|---|
| **0 · Descoberta** | Fontes, vínculo CT-e → placa, linha de base por rota; teste da hipótese de onde se acumulam as horas paradas | Usuário valida dicionário, vínculo CT-e → placa e linha de base |
| **1 · Torre Mínima** | O CT-e no TTL abre a viagem sozinho; % do SLA consumido; painel e quatro alertas, ainda sem GPS | Plantonistas usam a torre mínima em paralelo ao processo atual |
| **2 · Fundação** | Login, RBAC, auditoria, Docker Compose, backup; healthcheck e heartbeat do worker | — |
| **3 · GPS e paradas** | Posições, detecção e classificação de paradas; cascata do lead time por viagem | — |
| **4 · Motor de prazo** | ETA por simulação de jornada, risco em três eixos; incidentes, escalonamento, SSE | Backtest aprovado (antecedência do aviso e taxa de ruído) |
| **5 · Plantão e gestão** | Passagem de plantão, relatórios, telas de admin; calculadora de SLA viável | — |
| **6 · Homologação** | Operação paralela com plantonistas reais; calibração de parâmetros, runbook e manual | 100% das viagens no painel e todo alerta crítico com ACK → produção |

### Perguntas que só a empresa responde

As três primeiras bloqueiam o projeto; sem elas a viagem não abre sozinha. Vale levá-las à reunião de kick-off antes de rodar a Fase 0.

1. Como o TTL liga o CT-e à placa e ao motorista (tabela interna, MDF-e, campo livre)? Qual campo guarda a data e hora de autorização?
2. A empresa emite MDF-e nas viagens dentro da Bahia? Em que momento ele é encerrado?
3. Qual é o rastreador, com que frequência ele manda posições e se tem macros de jornada?
4. Uma viagem pode ter mais de um cliente ou destino? Há tanque compartimentado ou bitrem?
5. Quem definiu o SLA de 48 h e o que ele pressupõe? A convenção coletiva da categoria permite até 4 h extras?
6. Existe gerenciadora de risco com plano de viagem e pontos de parada autorizados?
7. A planilha de gestão é o arquivo de trabalho diário da equipe? Onde ela fica?
8. Qual é o sistema operacional do servidor, e Docker é permitido?
9. Quantos plantonistas trabalham por turno e como dividem as viagens hoje?
10. O dado de horas não justificadas vai entrar na avaliação do motorista? A resposta define o fluxo de contestação.

### O que mudou no prompt v2

A v2 mantém a estrutura da v1 (19 seções, mesma stack, mesmas paradas de validação) e reescreve as partes abaixo. O prompt v2 completo está na Parte 2.

| Seção da v2 | Mudança |
|---|---|
| Topo | Resumo de 10 mudanças para o executor ler antes de começar |
| §2 | Hipótese de trabalho com a conta física da rota; tabela de categorias de tempo (orçado, extraordinário, não justificado, pendente) |
| §3 | Regras por tipo de CT-e, cancelamento com movimento, vínculo CT-e → veículo, matriz de precedência entre fontes, teste da hipótese na Fase 0 |
| §4 | Matriz de parâmetros legais pós-ADI 5322, com fundamento e validação obrigatória; ANTT com as alterações e a revisão de 2026 |
| §5 | RF-17 a RF-31: conflitos, snapshot, cascata, calculadora de SLA, incidentes, conformidade, emergência, qualidade da baixa, backtest, multi-entrega, contestação, heartbeat, carteira, macros, modo TV |
| §7–8 | PostGIS, outbox com `LISTEN/NOTIFY`, worker único com trava, `viagem_calculo` separada, posições particionadas, parâmetros com vigência, auditoria encadeada, CPF com HMAC; 30 tabelas |
| §9–10 | Três eixos de estado com histerese, abertura sem perda, relógio de jornada, ETA por simulação (P50/P80), stay-points, ciclo de vida de alertas, incidentes, 22 regras |
| §11 | OTD contratual e ajustado, cascata, cobertura de classificação, antecedência do aviso, erro do ETA, ganho com controle de sazonalidade |
| §12 | Sessão por cookie (funciona com SSE), CSRF, conta de dispositivo, base legal por finalidade, RIPD, contestação |
| §16 | Roadmap com Torre Mínima na Fase 1 e gates explícitos |

O modelo de dados da §8 rodou sem erro num PostgreSQL 16 de teste, com os tipos geográficos trocados por um tipo simples porque o PostGIS não estava disponível no ambiente.

### Fontes

- [STF — notícia do julgamento da ADI 5322](https://noticias.stf.jus.br/?p=58525)
- [CNT — impactos da ADI 5322 (tempo de espera, fracionamento das 11 h)](https://cdn.cnt.org.br/diretorioVirtualPrd/565b9d74-1970-489b-bf9b-f0e832d40ff6.pdf)
- [DNIT — guia do STRPP (Res. ANTT 5.998/2022 e alterações)](https://www.gov.br/dnit/pt-br/assuntos/infraestrutura-rodoviaria/produtos-perigosos/strpp__guia_do_usuario-v3.pdf)
- [TranspNet — revisão do regulamento de produtos perigosos em 2026](https://www.transp.net/blog/posts/transporte-produtos-perigosos-2025-guia-completo/)
- [Res. CONTRAN 525/2015](https://www.gov.br/transportes/pt-br/assuntos/transito/conteudo-contran/resolucoes/resolucao5252015c.pdf)
- [Fórum ACBr — CT-e 3.00 sem grupo de veículo](https://www.projetoacbr.com.br/forum/topic/38708-transportador-na-nf-e-40/)
- [Emsampa — Salvador → LEM, 953 km](https://www.emsampa.com.br/rotas_rodoviarias_VI/salvador_lemagalhaes.htm)

---

## Parte 2 — Prompt v2 completo (para colar no Claude Code)

> **Como usar:** cole este arquivo inteiro no Claude Code da máquina da empresa, na pasta onde o projeto vai morar, junto com as fontes (planilha de gestão de frota, export ou acesso ao painel de gestão de frota/rastreador e ao TTL). O trabalho é feito por fases, com paradas de validação (gates).
>
> **Versão:** 2.0 · 01/12/2026 · substitui a v1.

#### O que mudou em relação à v1 (leia antes de começar)

1. **Descanso legal atualizado:** o descanso de 11 h é **contínuo** (o STF, na ADI 5322, declarou inconstitucional o fracionamento 8 h + 3 h) e o **tempo de espera conta como jornada**. Todo parâmetro legal tem fundamento e precisa de validação do jurídico (§4.2).
2. **Estados em três eixos:** a viagem tem *fase* (ciclo de vida), *movimento* (em movimento/parado/sem sinal) e *situação do prazo* (no prazo/em risco/atrasada). A v1 misturava tudo num status só (§9).
3. **Fim da contagem dupla:** descanso legal que já está dentro do SLA é **tempo orçado**, não "justificado". Só o tempo **extraordinário** justificado empurra o *prazo ajustado* (§10.2).
4. **Vínculo CT-e → caminhão:** o CT-e (leiaute 3.00 em diante) não carrega placa nem motorista; isso fica no MDF-e. A Fase 0 precisa descobrir a ponte (§3.3).
5. **Nenhum CT-e se perde:** viagem anterior sem baixa ou CT-e sem veículo vai para uma **fila de conflitos** com alerta crítico, nunca é descartado em silêncio (§9.4).
6. **Alertas por condição + incidentes:** um alerta aberto por (regra, escopo), severidade sobe no mesmo registro, histerese, reabertura; alertas da mesma viagem viram um **incidente** (§10.7).
7. **ETA por simulação de jornada** (P50/P80) e detecção do **degrau de 11 h** (§10.4).
8. **Cascata do lead time**, **calculadora de SLA viável**, **backtest do motor**, **conformidade pré-viagem**, **fluxo de emergência** e **qualidade da baixa** entram como requisitos (§5).
9. **Infra corrigida:** PostGIS, outbox + `LISTEN/NOTIFY` para SSE, worker único com trava, posições particionadas, mapa offline em PMTiles, heartbeat do motor, CPF com HMAC, auditoria encadeada por hash (§7, §8, §12).
10. **Roadmap:** uma **Torre Mínima** só com o TTL entra na Fase 1, antes do GPS e do motor completo (§16).

---

### 1. Papel, missão e regras de conduta

Você é o **engenheiro de software líder** deste projeto. Vai projetar, construir, testar e implantar em **servidor local** a **Torre de Controle da Frota**: um espelho quase em tempo real das viagens, que **começa a acompanhar cada viagem automaticamente quando o CT-e é autorizado no TTL**, mostra **onde o tempo da viagem está sendo gasto** e alerta os plantonistas quando uma viagem corre risco de passar do prazo.

O backend é o coração e deve sair **formalizado e robusto**, seguindo este documento. O front-end (HTML/CSS/JS) fica a seu critério de design, desde que cumpra os requisitos de tela da **§15**.

**Regras de conduta (obrigatórias):**

1. **Nunca invente dados, colunas ou integrações.** Se algo da fonte não existir ou estiver ambíguo, registre em `docs/PENDENCIAS.md` e pergunte.
2. Trabalhe **por fases** (§16). Ao fim de cada fase, pare, mostre o que foi feito e peça validação antes de seguir.
3. Toda regra de negócio numérica (prazos, tolerâncias, limites, raios, margens) vai para a tabela **`parametro`** versionada (§8), nunca fixa no código. Os valores entre `<>` neste documento são **iniciais** e ajustáveis.
4. **Parâmetros legais** (jornada, descanso, direção) só entram em produção com `validado_por` preenchido. Enquanto não validados, o sistema mostra o selo "parâmetro legal não validado" no admin e nos relatórios.
5. **Nunca escreva nas fontes** (TTL, rastreador, planilha). Acesso somente leitura. Nada de scraping de tela sem autorização por escrito.
6. Domínio em **português**, infraestrutura em **inglês** (ex.: `domain/viagem.py`, `infra/db/session.py`). Seja consistente.
7. Commits pequenos e descritivos (Conventional Commits) em repositório Git local.
8. **Na dúvida entre prever e medir, meça primeiro.** O objetivo número um é tornar visível onde o tempo da viagem é gasto.

---

### 2. Contexto do negócio e hipótese de trabalho

- Empresa de transporte rodoviário de **produtos perigosos** sediada na Bahia.
- Rota de referência: **Candeias/BA → Luís Eduardo Magalhães/BA** (≈ 920 km, a confirmar), prazo esperado de **48 h** a partir da autorização do CT-e (após carregamento e emissão da NF-e).
- Problema: viagens estão levando **72–96 h**. A empresa precisa enxergar isso em tempo real, agir cedo (apoiar o motorista, remover bloqueios) e **medir** o desvio.
- Cada **plantonista** (turno) acompanha as viagens e trata os alertas do seu plantão.

#### 2.1 Hipótese de trabalho (a testar na Fase 0)

Uma conta de ordem de grandeza (920 km; 50–60 km/h; jornada de 8 h + 2 h extras; 11 h contínuas de descanso) dá um **lead time físico de ≈ 30–33 h** quando a direção cabe em duas jornadas, e **≈ 45 h** quando não cabe e entra um segundo descanso de 11 h (o **degrau**). Como as viagens levam 72–96 h, a hipótese é que **27 h a 66 h por viagem são tempo parado** (pátio de origem após o CT-e, paradas sem motivo, fila e descarga no destino) ou **baixa registrada tarde**, não velocidade.

Consequências para o produto:
- A primeira entrega de valor é a **cascata do lead time** (§11), não a precisão do ETA.
- O tempo de espera no carregamento consome jornada do motorista e pode empurrar a viagem para o degrau. O sistema precisa mostrar isso.
- A safra no oeste baiano altera filas em LEM. O ganho do projeto se mede contra o **mesmo período do ano anterior**.

#### 2.2 Princípio de justiça operacional (obrigatório)

O sistema separa o tempo da viagem em categorias e **nunca** apresenta descanso legal como falha do motorista:

| Categoria | O que é | Efeito no prazo |
|---|---|---|
| **Orçado** | Direção e descansos/pausas legais **já previstos no SLA** da rota | Nenhum (já está no SLA) |
| **Extraordinário justificado** | Fiscalização, fila no cliente, pane, clima, interdição de via, acidente, emergência, descanso legal **excedente** causado por espera | Empurra o **prazo ajustado** |
| **Não justificado** | Parada sem motivo aceito após análise | Conta como atraso imputável |
| **Pendente** | Parada ainda não classificada | Aparece separada; nunca é imputada antes de classificada |

Um descanso legal excedente **herda a categoria da sua causa** e é exibido como "descanso legal (induzido por: <causa>)". O alvo é chegar mais rápido **com segurança**: o sistema nunca sugere encurtar descanso, nunca exibe ranking de velocidade de motoristas na tela de sala e só usa dado de motorista em avaliação com fluxo de contestação (§12.3).

---

### 3. Fontes de dados, gatilho e vínculo (Fase 0)

#### 3.1 Fontes

| Fonte | O que se espera | Ação na Fase 0 |
|---|---|---|
| **TTL** (sistema interno onde o CT-e é emitido) | CT-e autorizados/cancelados, data/hora de autorização, nº da viagem/OS, cliente, origem/destino, NF-e vinculada; possivelmente MDF-e e o vínculo com placa/motorista | Descobrir a forma de acesso (banco somente leitura, API, export agendado). Mapear campo de **autorização** do CT-e, **tipo** do CT-e, cancelamento, e **onde está o vínculo com o veículo** |
| **MDF-e** (via TTL ou outro emissor) | Placa de tração, até 3 reboques, condutor, CT-es/NF-es vinculados, UFs do percurso, **evento de encerramento** | Confirmar se a empresa emite MDF-e nas viagens intraestaduais e quando encerra |
| **Painel de gestão de frota / rastreador** | Posições (lat/lon, velocidade, ignição, hora do equipamento), possivelmente **macros** de jornada e botão de pânico | Descobrir fornecedor, forma de acesso, **frequência das posições** com veículo andando e parado, atraso típico de entrega e se há macros |
| **Planilha de gestão de frota** (.xlsx) | Cadastro de veículos, motoristas (MOPP), rotas, clientes, programação de cargas | Ler todas as abas, dicionário de dados, identificar chaves. **Confirmar se é o arquivo de trabalho diário da equipe** |

#### 3.2 Gatilho de início (confirmado pelo usuário — não perguntar de novo)

`GATILHO_INICIO_VIAGEM = CTE_AUTORIZADO`. O relógio do SLA começa na data/hora de **autorização** do CT-e.

Regras por tipo (confirmar os códigos na Fase 0):
- **CT-e normal:** abre ou se vincula à viagem. Com mais de um CT-e na mesma viagem, vale o **primeiro autorizado**.
- **CT-e complementar:** **não** abre viagem; apenas se vincula.
- **CT-e substituto:** herda a viagem do CT-e substituído; `inicio_em` não muda.
- **Contingência:** usar a data/hora de autorização quando existir; senão a de emissão, marcando `inicio_estimado = true` no snapshot.
- **Cancelamento:** se a viagem existe só por aquele CT-e e **ainda não houve movimento**, vai para `CANCELADA` com alerta. **Se já houve movimento**, nada é cancelado automaticamente: abre conflito `CANCELAMENTO_COM_MOVIMENTO` (CRÍTICO) para decisão humana.
- Todos os horários com fuso explícito; `America/Bahia` (UTC−3, sem horário de verão).

#### 3.3 Vínculo CT-e → veículo/motorista (bloqueante)

Desde o leiaute 3.00, o CT-e rodoviário não traz o grupo de veículo; placa e condutor ficam no MDF-e. Ordem de resolução a implementar (ajustar ao que a Fase 0 encontrar):
1. Tabela/campo interno do TTL que liga CT-e/OS à placa e ao motorista.
2. MDF-e que contém a chave do CT-e.
3. Programação da planilha (mesmo cliente/destino/data) — **só como sugestão** para o plantonista confirmar.
4. Sem vínculo ⇒ conflito `CTE_SEM_VEICULO` (CRÍTICO). O CT-e nunca é descartado.

#### 3.4 Fonte da verdade por atributo

Gerar `docs/MATRIZ_PRECEDENCIA.md`, uma linha por atributo, dizendo qual fonte vence em caso de divergência. Ponto de partida (confirmar):

| Atributo | Precedência |
|---|---|
| Início da viagem | TTL (autorização do CT-e) |
| Veículo e reboques da viagem | MDF-e > vínculo interno do TTL > planilha |
| Motorista da viagem | MDF-e > TTL > planilha |
| Cadastro do veículo e do motorista (MOPP, certificados) | Planilha |
| Posição, velocidade, ignição, macros | Rastreador |
| Chegada | Geocerca > encerramento do MDF-e > baixa manual |

#### 3.5 Entregáveis da Fase 0

- `docs/DICIONARIO_DE_DADOS.md` — cada fonte, cada campo, tipo, exemplo, qualidade (nulos, duplicados, formatos, fusos).
- `docs/MAPEAMENTO_FONTES.md` — de qual coluna de qual fonte vem cada atributo do modelo da §8.
- `docs/MATRIZ_PRECEDENCIA.md` (§3.4).
- `docs/LINHA_DE_BASE.md` — lead time por rota (média, P50, P80, P90), por mês (sazonalidade), volume de viagens, % de viagens dentro do SLA.
- `docs/HIPOTESE_ATRASO.md` — **teste da hipótese da §2.1** com os dados que existirem: decomposição do lead time histórico (pátio de origem, trânsito, destino), diferença entre chegada por GPS e baixa manual, se houver posições históricas.
- `data/backtest/` — conjunto anonimizado de viagens históricas com posições, para o backtest do motor (RF-25).
- `docs/PARAMETROS_LEGAIS.md` — a matriz da §4.2 pronta para o jurídico/RH validar.
- `docs/PENDENCIAS.md` — perguntas abertas, em ordem de prioridade (bloqueantes primeiro).
- **Parar e pedir validação.**

---

### 4. Normas e legislação

#### 4.1 Referências e como viram requisito

| Referência | O que governa | Como aparece no projeto |
|---|---|---|
| **ISO/IEC 25010:2023** (9 características) | Qualidade do produto | RNF da §6, cada um com métrica verificável |
| **ISO/IEC/IEEE 12207** | Processos de ciclo de vida | Fases, rastreabilidade requisito → código → teste (`docs/RASTREABILIDADE.md`) |
| **ISO/IEC/IEEE 29148** | Engenharia de requisitos | Requisitos com ID, critério de aceite testável, prioridade MoSCoW |
| **ISO/IEC 27001:2022 / 27002** | Segurança da informação | Controle de acesso, auditoria, backup, segredos (§12) |
| **ISO 39001** | Segurança viária em frotas | Alertas de direção contínua, parada proativa, resposta a emergências |
| **ISO 9001** | Melhoria contínua (PDCA) | Relatório semanal de causas e ações corretivas |
| **Resolução ANTT nº 5.998/2022**, alterada pelas Res. 6.016/2023 e 6.056/2024 | Transporte rodoviário de produtos perigosos | Nº ONU/classe de risco; paradas só em locais adequados; registro de ocorrências/emergências. **A ANTT abriu revisão do regulamento em 2026**: confirmar a norma vigente na Fase 6 |
| **Lei 13.103/2015** + **ADI 5322 (STF, jun/2023)** + CTB art. 67-C + Res. CONTRAN 525/2015 | Jornada, direção e descanso | Motor de jornada (§10.3), parâmetros da §4.2, validados pelo jurídico |
| **LGPD (Lei 13.709/2018)**, incluindo **art. 20** | Dados pessoais do motorista (nome, CPF, localização) e decisões automatizadas | Minimização, base legal por finalidade, retenção, contestação (§12.3) |

#### 4.2 Parâmetros legais iniciais (validar com jurídico/RH antes da Fase 4)

| Chave | Valor inicial | Fundamento | Observação |
|---|---|---|---|
| `DIRECAO_CONTINUA_MAX_MIN` | 330 | CTB art. 67-C | 5 h 30 contínuas |
| `PAUSA_DIRECAO_MIN` / `PAUSA_A_CADA_DIRECAO_MIN` | 30 / 360 | CTB art. 67-C §1º | Confirmar se o fracionamento da pausa de 30 min segue válido |
| `DESCANSO_INTERJORNADA_H` | 11 **contínuas** | CLT art. 235-C e CTB art. 67-C, após a ADI 5322 | Fracionamento (8 h + 3 h) e coincidência com paradas obrigatórias declarados inconstitucionais |
| `JORNADA_NORMAL_H` | 8 | CLT art. 235-C | |
| `HORAS_EXTRAS_MAX_H` | 2 | CLT art. 235-C | Até 4 h só se a convenção coletiva previr — confirmar |
| `REFEICAO_MIN_H` | 1 | CLT art. 235-C | |
| `TEMPO_ESPERA_CONTA_JORNADA` | `true` | ADI 5322 | A exclusão do tempo de espera da jornada foi declarada inconstitucional |
| `PERMITE_DESCANSO_VEICULO_EM_MOVIMENTO` | `false` | ADI 5322 | Vale para operação em dupla |
| `DESCANSO_SEMANAL_H` | a validar | CLT art. 235-D, após a ADI 5322 | Acúmulo/fracionamento do descanso semanal declarado inconstitucional |

Cada linha vira registro na tabela `parametro` com `fundamento`, `requer_validacao_juridica = true`, `validado_por` e `validado_em`.

---

### 5. Requisitos funcionais (RF)

Prioridade MoSCoW: **M** = obrigatório, **S** = deveria, **C** = poderia. A coluna **Fase** indica onde o requisito é entregue (§16).

| ID | Requisito | Prio | Fase | Critério de aceite |
|---|---|---|---|---|
| RF-01 | Ingerir periodicamente as fontes com intervalo configurável | M | 1 (TTL), 3 (rastreador) | Nova linha na fonte aparece em ≤ intervalo + 1 min |
| RF-02 | Detectar CT-e autorizado e **abrir viagem automaticamente** em `DOCUMENTADA`, resolvendo o vínculo da §3.3 | M | 1 | Fixture: CT-e autorizado ⇒ viagem criada + alerta `INICIO_ACOMPANHAMENTO`; regras por tipo de CT-e testadas |
| RF-03 | Calcular **prazo contratual** (início + SLA + tolerância, do snapshot) e **prazo ajustado** (contratual + horas extraordinárias justificadas) | M | 1 / 3 | Candeias→LEM com SLA 48 h e tolerância 4 h ⇒ prazo contratual correto; 3 h de fiscalização justificada ⇒ ajustado +3 h |
| RF-04 | Calcular **ETA P50/P80**, **situação do prazo** e **estado de movimento** a cada ciclo | M | 1 (só tempo), 4 (simulação) | §10.4 e §10.5 |
| RF-05 | Gerar alertas por regra (§10.7) e entregá-los em tempo real | M | 1 / 4 | Alerta no painel em ≤ 5 s após gerado (SSE) |
| RF-06 | Plantonista **reconhece (ACK)**, **trata** e **resolve** com motivo padronizado e resultado (acionável, falso positivo, sem ação necessária) | M | 1 / 4 | Alerta não some sem tratamento; histórico registrado |
| RF-07 | **Escalonamento** em cadeia configurável (plantonista → supervisor → gestor); alerta sem plantão aberto escala na hora | M | 4 | Teste temporal com relógio congelado |
| RF-08 | Registrar e **classificar paradas** nas categorias da §2.2, com classificação automática (§10.6) e manual | M | 3 | Horas por categoria batem com fixture; extraordinária justificada move o prazo ajustado |
| RF-09 | **Gestão de plantão**: abertura, passagem com resumo automático e **aceite** de quem assume, fechamento | M | 5 | Passagem gerada com pendências abertas; aceite registrado |
| RF-10 | Encerrar viagem na chegada (geocerca, encerramento do MDF-e ou baixa manual), registrando `chegada_fonte` | M | 1 (baixa) / 3 (geocerca) | Fase `ENTREGUE`, KPIs calculados |
| RF-11 | **Relatório analítico** (§11) em tela e export PDF/XLSX/CSV | M | 5 | Números batem com consulta SQL de referência |
| RF-12 | Manutenção de rotas/SLAs, parâmetros e regras via admin, **com vigência** | M | 5 | Alteração auditada, vale para viagens **novas**; viagens abertas mantêm o snapshot |
| RF-13 | Linha do tempo da viagem nos três eixos + documentos, paradas, alertas, tratativas | M | 3 | Visível no detalhe da viagem |
| RF-14 | Mapa com posição atual, **offline** (PMTiles locais) | S | 3 | Mapa funciona com a internet externa desligada |
| RF-15 | Detecção de **desvio de rota** pelo corredor (§10.6) | C | 4 | Configurável por rota |
| RF-16 | Notificação externa (e-mail/Teams/WhatsApp corporativo) para críticos | C | 6 | Interface plugável; desligada por padrão |
| RF-17 | **Fila de conflitos** (CT-e sem veículo ou rota, veículo com viagem aberta, cancelamento com movimento, documento duplicado) | M | 1 | Nenhum CT-e autorizado deixa de aparecer como viagem **ou** como conflito |
| RF-18 | **Snapshot de parâmetros** na abertura da viagem (SLA, tolerância, versão das regras e dos parâmetros legais) | M | 1 | Mudar o SLA da rota não altera KPIs de viagens já abertas ou encerradas |
| RF-19 | **Cascata do lead time** por viagem e agregada (§11.2) | M | 3 | Soma dos segmentos = lead time total, testado |
| RF-20 | **Calculadora de SLA viável** por rota (§10.8) | M | 5 | SLA abaixo do mínimo legal exige justificativa para salvar e gera alerta |
| RF-21 | **Incidente por viagem** agrupando alertas | M | 4 | Painel mostra 1 incidente por viagem com N alertas |
| RF-22 | **Conformidade pré-viagem** no gatilho (MOPP do motorista; CIV/CIPP/CRLV do equipamento — lista final do SSMA) | M | 4 | Documento vencido ⇒ alerta crítico; sem dado ⇒ "sem dado", nunca "OK" |
| RF-23 | **Fluxo de emergência** (botão de pânico do rastreador ou registro manual) com nº ONU, classe de risco, contatos do plano de emergência e cronômetro | M | 4 | Emergência fura a fila, toca som contínuo até ACK |
| RF-24 | **Qualidade da baixa**: diferença entre entrada na geocerca e baixa manual | M | 3 | KPI por plantão e por cliente |
| RF-25 | **Backtest do motor** sobre viagens históricas (§17.4) | M | 4 | Relatório de antecedência do aviso, precisão e volume de alertas; gate da Fase 4 |
| RF-26 | **Multi-entrega** (N entregas por viagem) e **composição veicular** (tração + até 3 reboques) | S | 3 | Viagem com 2 entregas fecha só na última |
| RF-27 | **Contestação** de classificação de parada (LGPD art. 20) | S | 5 | Contestação registrada, decidida por pessoa, histórico preservado |
| RF-28 | **Heartbeat do motor** e faixa "motor parado há X min" no painel | M | 2 | Matar o worker ⇒ faixa em ≤ 3 ciclos |
| RF-29 | **Carteira por plantonista** (divisão das viagens ativas) | C | 5 | Filtro "minhas viagens"; passagem por carteira |
| RF-30 | **Macros do rastreador** classificando paradas | C | 3 | Só se a Fase 0 confirmar macros |
| RF-31 | **Modo TV** com conta de dispositivo somente leitura | S | 1 | Tela da sala não desloga; não tem ações |

---

### 6. Requisitos não funcionais — ISO/IEC 25010:2023

| Característica | Requisito (RNF) | Métrica/verificação |
|---|---|---|
| **Adequação funcional** | Prazos, ETA, categorias de tempo e KPIs corretos | 100% dos testes de regra de negócio passando; casos de borda: virada de dia, CT-e em contingência, posições fora de ordem, viagem cruzando o fim do mês (partição) |
| **Eficiência de desempenho** | Painel < 2 s com 300 viagens ativas; ciclo de cálculo < 10 s; consulta de posições da viagem < 500 ms | Teste de carga com dados sintéticos e 6 meses de posições particionadas |
| **Compatibilidade** | Adapters isolados por fonte; troca de fonte não afeta o domínio | Interface `SourceAdapter`; testes de contrato com amostras reais |
| **Capacidade de interação** | Plantonista trata um incidente em ≤ 3 cliques; leitura em monitor de sala | Teste com plantonistas reais na Fase 6 |
| **Confiabilidade** | Fonte fora do ar não derruba nada (dados marcados como defasados); worker morto é detectado; reinício automático; backup diário restaurável | Testes de falha (fonte cai, worker morre, banco reinicia); restauração mensal documentada |
| **Segurança** | Login obrigatório, RBAC, Argon2id, sessão com expiração, auditoria encadeada por hash, HTTPS interno | Checklist OWASP ASVS nível 1; verificação diária da cadeia de auditoria |
| **Manutenibilidade** | Camadas, cobertura ≥ 80% no domínio, lint e type-check | `pytest --cov`, `ruff`, `mypy --strict` no domínio |
| **Flexibilidade** | Sobe com um comando em Linux; roteiro alternativo em Windows | `docker compose up -d`; roteiro NSSM documentado e testado |
| **Proteção (safety)** | Nunca sugere encurtar descanso; avisa antes do limite de direção; SLA abaixo do mínimo legal é bloqueado | Regras `APROXIMANDO_LIMITE_DIRECAO`, `DIRECAO_CONTINUA_EXCEDIDA` e `SLA_ABAIXO_DO_LEGAL` testadas |

---

### 7. Arquitetura

#### 7.1 Estilo e processos

**Monólito modular** em camadas (Clean/Hexagonal), num servidor local. Quatro processos:

```
┌──────────────────────────── Servidor local ─────────────────────────────┐
│ [Fontes, só leitura]  TTL (CT-e/MDF-e)  │  Rastreador  │  Planilha .xlsx  │
│                │                    │                 │                   │
│        ┌───────▼────────────────────▼─────────────────▼───────┐           │
│        │ WORKER (processo único, trava por advisory lock)     │           │
│        │  ingestão → staging → validação → upsert idempotente │           │
│        │  ciclo: paradas → jornada → ETA → prazo → alertas    │           │
│        │  grava mudanças + outbox NA MESMA TRANSAÇÃO          │           │
│        └───────────────┬──────────────────────────────────────┘           │
│                        ▼  NOTIFY                                          │
│        PostgreSQL 16 + PostGIS (dados, outbox, auditoria, heartbeat)      │
│                        ▲  LISTEN                                          │
│        ┌───────────────┴──────────────┐                                   │
│        │ API (FastAPI): REST + SSE    │  replay por Last-Event-ID         │
│        └───────────────┬──────────────┘                                   │
│                        ▼                                                  │
│        PROXY (Caddy): HTTPS interno, front estático, PMTiles, SSE sem buffer │
└───────────────────────────────────────────────────────────────────────────┘
```

- O **worker** é o único que roda jobs. Ao iniciar, pega `pg_try_advisory_lock(<id>)`; se outro worker já tem a trava, fica em espera. Isso impede ciclos duplicados.
- **Outbox:** toda mudança que deve ir ao painel grava uma linha em `outbox_evento` na mesma transação, seguida de `NOTIFY torre_eventos`. A API faz `LISTEN`, lê a outbox e publica no SSE. O `id` da outbox é o `id` do evento SSE, o que permite **replay por `Last-Event-ID`** quando o navegador reconecta.
- **Campos calculados** (ETA, horas por categoria, movimento) ficam em `viagem_calculo`, escrita só pelo worker. A tabela `viagem` guarda o que pessoas editam, com `version` para controle otimista. Assim o ciclo de 60 s não gera conflito com o plantonista.

#### 7.2 Stack (backend obrigatória; front livre)

- **Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Alembic**.
- **PostgreSQL 16 + PostGIS 3** (geocercas, corredor, distância restante, locais). Extensões: `postgis`, `pgcrypto`, `btree_gist`. SQLite não é suportado (PostGIS e particionamento são obrigatórios).
- **Worker** com APScheduler (ou laço próprio) em processo separado da API.
- **SSE** com `sse-starlette`; autenticação por **cookie de sessão** (o navegador não envia cabeçalho `Authorization` em SSE).
- **openpyxl/pandas** para planilhas; **ReportLab** para PDF (funciona em Windows sem GTK; WeasyPrint só se o servidor for Linux com Docker).
- **Caddy** como proxy, com `flush_interval -1` na rota de SSE.
- **Mapa offline:** MapLibre GL JS (ou Leaflet) servido localmente + arquivo **PMTiles** da Bahia (extrato OSM gerado uma vez e copiado para o servidor).
- **argon2-cffi**, **structlog** (logs JSON), **Hypothesis** (testes de propriedade), **time-machine** (relógio congelado), **pytest, pytest-cov, ruff, mypy, pre-commit**.
- **Docker Compose**; roteiro alternativo Windows com PostgreSQL + PostGIS nativos e serviços via NSSM.

#### 7.3 Estrutura de pastas

```
torre-controle-frota/
├── backend/
│   ├── app/
│   │   ├── domain/            # sem framework: viagem (3 eixos), jornada, prazo, paradas, alertas, incidentes, KPIs
│   │   ├── services/          # casos de uso: abrir_viagem, resolver_conflito, classificar_parada, recalcular_viagem...
│   │   ├── adapters/
│   │   │   ├── sources/       # ttl.py, mdfe.py, rastreador.py, planilha_frota.py
│   │   │   ├── notifiers/     # email.py, teams.py (desligados por padrão)
│   │   │   └── repositories/
│   │   ├── api/               # routers, schemas, auth, sse
│   │   ├── worker/            # laço principal, trava, heartbeat, jobs (ingestão, ciclo, escalonamento, partições, backup)
│   │   ├── reports/           # analítico, cascata, passagem de plantão, PDCA semanal
│   │   └── config.py          # pydantic-settings (.env) — só infraestrutura; regras de negócio ficam na tabela parametro
│   ├── migrations/            # Alembic
│   └── tests/                 # unit/, property/, integration/, contract/, backtest/, fixtures/
├── frontend/
├── tools/                     # simular_viagem.py, backtest.py, gerar_pmtiles.md, carga_sintetica.py
├── data/                      # entrada/ (cópias da planilha), backtest/ (anonimizado), tiles/ (PMTiles)
├── deploy/                    # docker-compose.yml, Caddyfile, scripts de backup e watchdog
├── docs/                      # ADRs, dicionário, matriz de precedência, parâmetros legais, LGPD, runbook, manual
└── scrum/                     # backlog, sprints, atas
```

#### 7.4 ADRs mínimos (`docs/adr/NNNN-titulo.md`)

0001 stack · 0002 gatilho e regras por tipo de CT-e · 0003 vínculo CT-e → veículo · 0004 três eixos de estado · 0005 tempo orçado × extraordinário · 0006 ETA por simulação de jornada · 0007 ciclo de vida de alertas e incidentes · 0008 outbox + LISTEN/NOTIFY · 0009 particionamento de posições e retenção · 0010 mapa offline.

---

### 8. Modelo de dados (PostgreSQL 16 + PostGIS)

Implemente via Alembic. `timestamptz` em tudo (exibição em `America/Bahia`), UUID como PK nas entidades, `created_at/updated_at` em toda tabela mutável (trigger de `updated_at`). Coordenadas em `geography(Point, 4326)`.

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- ===================== Tipos =====================
CREATE TYPE fase_viagem AS ENUM
  ('PROGRAMADA','CARREGANDO','DOCUMENTADA','EM_TRANSITO','NO_DESTINO','ENTREGUE','CANCELADA');
  -- PROGRAMADA/CARREGANDO só existem se a Fase 0 achar fonte para elas
CREATE TYPE estado_movimento AS ENUM ('EM_MOVIMENTO','PARADO','SEM_SINAL','DESCONHECIDO');
CREATE TYPE situacao_prazo   AS ENUM ('NO_PRAZO','EM_RISCO','ATRASADA');

-- ===================== Cadastros =====================
CREATE TABLE veiculo (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  placa text NOT NULL UNIQUE,                 -- normalizada: maiúsculas, sem hífen
  papel text NOT NULL CHECK (papel IN ('TRACAO','REBOQUE')),
  tipo text,                                  -- tanque, graneleiro, baú...
  civ_validade date, cipp_validade date, crlv_validade date,  -- lista final validada pelo SSMA
  ativo boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE motorista (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nome text NOT NULL,
  cpf_hmac text UNIQUE,                       -- HMAC-SHA256(cpf, CPF_PEPPER); pepper só no .env, nunca no banco
  cpf_final char(2),                          -- exibição ***.***.***-NN
  telefone text,
  mopp_validade date,
  ativo boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE local (                          -- bases, clientes, postos, pontos de parada, postos fiscais
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nome text NOT NULL,
  tipo text NOT NULL CHECK (tipo IN ('BASE','CLIENTE','POSTO','PONTO_PARADA','POSTO_FISCAL','OFICINA','OUTRO')),
  autorizado_produto_perigoso boolean NOT NULL DEFAULT false,
  municipio_ibge char(7),
  geom geography(Point, 4326) NOT NULL,
  raio_m int,                                 -- nulo ⇒ parâmetro RAIO_LOCAL_PADRAO_M
  ativo boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_local_geom ON local USING gist (geom);

CREATE TABLE rota (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  descricao text NOT NULL,                    -- 'Candeias/BA → Luís Eduardo Magalhães/BA'
  origem_municipio_ibge char(7) NOT NULL,
  destino_municipio_ibge char(7) NOT NULL,
  origem_local_id uuid REFERENCES local(id),
  destino_local_id uuid REFERENCES local(id),
  distancia_km numeric(8,1),
  sla_horas numeric(6,1) NOT NULL,
  tolerancia_horas numeric(5,1) NOT NULL DEFAULT 0,
  velocidade_p50_kmh numeric(5,1),            -- calibrada pelo histórico (velocidade em movimento)
  velocidade_p20_kmh numeric(5,1),            -- usada no ETA P80
  fator_sinuosidade numeric(4,2),             -- nulo ⇒ parâmetro FATOR_SINUOSIDADE_PADRAO
  corredor geography(LineString, 4326),       -- aprendido do histórico ou desenhado no admin
  corredor_buffer_km numeric(5,1),            -- nulo ⇒ parâmetro CORREDOR_BUFFER_KM
  sla_viavel jsonb,                           -- saída da calculadora (§10.8): mínimo legal, jornadas, degrau
  ativo boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (origem_municipio_ibge, destino_municipio_ibge, origem_local_id, destino_local_id)
);

-- ===================== Núcleo =====================
CREATE TABLE viagem (                         -- campos que pessoas editam + marcos
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  codigo_externo text,                        -- nº da viagem/OS no TTL
  fase fase_viagem NOT NULL DEFAULT 'DOCUMENTADA',
  movimento estado_movimento NOT NULL DEFAULT 'DESCONHECIDO',
  situacao situacao_prazo NOT NULL DEFAULT 'NO_PRAZO',
  veiculo_tracao_id uuid NOT NULL REFERENCES veiculo(id),
  motorista_id uuid REFERENCES motorista(id),
  rota_id uuid REFERENCES rota(id),
  cliente text, produto text, numero_onu char(4), classe_risco text,
  inicio_em timestamptz,                      -- autorização do 1º CT-e normal
  saida_origem_em timestamptz,
  chegada_em timestamptz,
  chegada_fonte text CHECK (chegada_fonte IN ('GEOCERCA','MDFE_ENCERRADO','BAIXA_MANUAL','PRESUMIDA')),
  baixa_registrada_em timestamptz,            -- quando a baixa manual foi lançada (qualidade da baixa)
  entregue_em timestamptz,
  prazo_contratual_em timestamptz,            -- início + SLA + tolerância do snapshot; nunca muda
  prazo_ajustado_em timestamptz,              -- contratual + horas extraordinárias justificadas
  parametros_snapshot jsonb NOT NULL DEFAULT '{}',  -- SLA, tolerância, versões de regras e parâmetros legais
  version int NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_viagem_ativa_tracao ON viagem (veiculo_tracao_id)
  WHERE fase NOT IN ('ENTREGUE','CANCELADA');
-- O índice protege a integridade, mas abrir_viagem NUNCA deixa o insert falhar em silêncio (§9.4).

CREATE TABLE viagem_composicao (
  viagem_id uuid NOT NULL REFERENCES viagem(id),
  posicao smallint NOT NULL CHECK (posicao BETWEEN 0 AND 3),   -- 0 = tração; 1..3 = reboques
  veiculo_id uuid NOT NULL REFERENCES veiculo(id),
  PRIMARY KEY (viagem_id, posicao)
);

CREATE TABLE entrega (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  viagem_id uuid NOT NULL REFERENCES viagem(id),
  sequencia smallint NOT NULL,
  cliente text,
  destino_local_id uuid REFERENCES local(id),
  destino_municipio_ibge char(7),
  chegada_em timestamptz, inicio_descarga_em timestamptz, fim_descarga_em timestamptz,
  status text NOT NULL DEFAULT 'PENDENTE' CHECK (status IN ('PENDENTE','NO_LOCAL','CONCLUIDA','CANCELADA')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (viagem_id, sequencia)
);

CREATE TABLE viagem_calculo (                 -- escrita só pelo worker; 1:1 com viagem
  viagem_id uuid PRIMARY KEY REFERENCES viagem(id),
  calculado_em timestamptz NOT NULL,
  motor_versao text NOT NULL,
  eta_modo text NOT NULL CHECK (eta_modo IN ('SIMULACAO_GPS','SO_TEMPO')),
  eta_p50_em timestamptz, eta_p80_em timestamptz,
  km_restantes numeric(8,1), pct_sla_consumido numeric(5,1),
  jornada_estado jsonb,                       -- relógio do motorista (§10.3)
  degrau_previsto boolean NOT NULL DEFAULT false,
  h_patio_origem numeric(6,2), h_direcao numeric(6,2), h_orcada numeric(6,2),
  h_extraordinaria_justificada numeric(6,2), h_nao_justificada numeric(6,2),
  h_pendente numeric(6,2), h_destino numeric(6,2),
  ultima_posicao_em timestamptz,
  dados_defasados boolean NOT NULL DEFAULT false
);

CREATE TABLE documento_viagem (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  viagem_id uuid REFERENCES viagem(id),       -- nulo enquanto o documento estiver em conflito
  tipo text NOT NULL CHECK (tipo IN ('CTE','MDFE','NFE','OUTRO')),
  subtipo text,                               -- CT-e: NORMAL, COMPLEMENTAR, SUBSTITUTO (códigos confirmados na Fase 0)
  chave_acesso char(44) UNIQUE,               -- identificador real; a v1 usava (tipo, numero), que se repete entre séries
  numero text NOT NULL, serie text,
  emitido_em timestamptz, autorizado_em timestamptz,
  situacao text NOT NULL CHECK (situacao IN ('AUTORIZADO','CANCELADO','ENCERRADO','DENEGADO')),
  cancelado_em timestamptz, encerrado_em timestamptz,
  chave_substituida char(44),
  fonte text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE conflito (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tipo text NOT NULL CHECK (tipo IN ('CTE_SEM_VEICULO','CTE_SEM_ROTA','VEICULO_COM_VIAGEM_ABERTA',
                                     'CANCELAMENTO_COM_MOVIMENTO','DOCUMENTO_DUPLICADO')),
  documento_id uuid REFERENCES documento_viagem(id),
  viagem_id uuid REFERENCES viagem(id),
  detalhe jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'ABERTO' CHECK (status IN ('ABERTO','RESOLVIDO')),
  resolucao text, resolvido_por uuid, resolvido_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- Posições: particionada por mês; retenção LGPD = DROP da partição antiga
CREATE TABLE posicao (
  veiculo_id uuid NOT NULL,
  registrado_em timestamptz NOT NULL,         -- hora do equipamento
  recebido_em timestamptz NOT NULL DEFAULT now(),
  geom geography(Point, 4326),
  velocidade_kmh numeric(5,1), ignicao boolean, odometro_km numeric(10,1),
  fonte text NOT NULL,
  PRIMARY KEY (veiculo_id, registrado_em, fonte)
) PARTITION BY RANGE (registrado_em);
CREATE INDEX ix_posicao_veic_tempo ON posicao (veiculo_id, registrado_em DESC);
-- job de manutenção cria a partição do mês seguinte e remove as anteriores a RETENCAO_POSICOES_DIAS

CREATE TABLE macro_rastreador (               -- só se a Fase 0 confirmar macros
  id bigserial PRIMARY KEY,
  veiculo_id uuid NOT NULL REFERENCES veiculo(id),
  registrado_em timestamptz NOT NULL,
  codigo text NOT NULL, descricao text, fonte text NOT NULL,
  UNIQUE (veiculo_id, registrado_em, codigo, fonte)
);

CREATE TABLE evento_viagem (                  -- linha do tempo, append-only
  id bigserial PRIMARY KEY,
  viagem_id uuid NOT NULL REFERENCES viagem(id),
  eixo text NOT NULL CHECK (eixo IN ('FASE','MOVIMENTO','PRAZO','DOCUMENTO','PARADA','ALERTA','HUMANO','SISTEMA')),
  tipo text NOT NULL,                         -- FASE_ALTERADA, PRAZO_ALTERADO, DOC_AUTORIZADO, PARADA_INICIO...
  ocorrido_em timestamptz NOT NULL,
  registrado_em timestamptz NOT NULL DEFAULT now(),
  payload jsonb NOT NULL DEFAULT '{}',
  autor text NOT NULL                         -- 'sistema' ou id do usuário
);

CREATE TABLE parada (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  viagem_id uuid NOT NULL REFERENCES viagem(id),
  inicio_em timestamptz NOT NULL, fim_em timestamptz,
  geom geography(Point, 4326),
  local_id uuid REFERENCES local(id),
  categoria text NOT NULL DEFAULT 'PENDENTE'
    CHECK (categoria IN ('ORCADA','EXTRAORDINARIA_JUSTIFICADA','NAO_JUSTIFICADA','PENDENTE')),
  motivo text CHECK (motivo IN ('DESCANSO_INTERJORNADA','PAUSA_DIRECAO','REFEICAO','ABASTECIMENTO',
                                'FISCALIZACAO','PANE','CLIMA','INTERDICAO_VIA','ESPERA_ORIGEM',
                                'FILA_CLIENTE','DESCARGA','ACIDENTE','EMERGENCIA','OUTRO')),
  causa_parada_id uuid REFERENCES parada(id), -- descanso excedente induzido por outra parada
  classificado_por text CHECK (classificado_por IN ('SISTEMA','MACRO','PLANTONISTA','MOTORISTA')),
  classificado_por_usuario uuid, classificado_em timestamptz,
  observacao text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE contestacao (                    -- LGPD art. 20
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  parada_id uuid NOT NULL REFERENCES parada(id),
  aberta_por uuid NOT NULL, argumento text NOT NULL,
  decisao text CHECK (decisao IN ('MANTIDA','RECLASSIFICADA')),
  decidido_por uuid, decidido_em timestamptz, fundamentacao text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE conformidade_checagem (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  viagem_id uuid NOT NULL REFERENCES viagem(id),
  item text NOT NULL,                         -- MOPP, CIV, CIPP, CRLV... (lista do SSMA)
  referencia text NOT NULL,                   -- placa ou motorista
  validade date,
  status text NOT NULL CHECK (status IN ('OK','A_VENCER','VENCIDO','SEM_DADO')),
  checado_em timestamptz NOT NULL DEFAULT now()
);

-- ===================== Incidentes, alertas e plantão =====================
CREATE TABLE incidente (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  viagem_id uuid REFERENCES viagem(id),
  tipo text NOT NULL DEFAULT 'OPERACIONAL' CHECK (tipo IN ('OPERACIONAL','EMERGENCIA','SISTEMA')),
  status text NOT NULL DEFAULT 'ABERTO' CHECK (status IN ('ABERTO','EM_TRATATIVA','RESOLVIDO')),
  severidade_max text NOT NULL CHECK (severidade_max IN ('INFO','ATENCAO','CRITICO')),
  responsavel_id uuid, plantao_id uuid,
  aberto_em timestamptz NOT NULL DEFAULT now(), resolvido_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_incidente_aberto ON incidente (viagem_id, tipo) WHERE status <> 'RESOLVIDO';

CREATE TABLE alerta (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  incidente_id uuid REFERENCES incidente(id),
  viagem_id uuid REFERENCES viagem(id),
  escopo text NOT NULL,                       -- 'viagem:<id>', 'fonte:TTL', 'rota:<id>', 'sistema'
  regra text NOT NULL, regra_versao int NOT NULL,
  severidade text NOT NULL CHECK (severidade IN ('INFO','ATENCAO','CRITICO')),
  mensagem text NOT NULL,
  contexto jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'ABERTO'
    CHECK (status IN ('ABERTO','RECONHECIDO','EM_TRATATIVA','ADIADO','RESOLVIDO')),
  condicao_ativa boolean NOT NULL DEFAULT true,
  nivel_escalonamento smallint NOT NULL DEFAULT 0,
  adiado_ate timestamptz, adiado_motivo text,
  aberto_em timestamptz NOT NULL DEFAULT now(),
  reconhecido_em timestamptz, resolvido_em timestamptz,
  ultima_avaliacao_em timestamptz,
  responsavel_id uuid, plantao_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_alerta_aberto ON alerta (regra, escopo) WHERE status <> 'RESOLVIDO';

CREATE TABLE tratativa_alerta (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  alerta_id uuid NOT NULL REFERENCES alerta(id),
  usuario_id uuid NOT NULL,
  acao text NOT NULL,                         -- CONTATO_MOTORISTA, ACIONOU_MANUTENCAO, CLASSIFICOU_PARADA...
  resultado text CHECK (resultado IN ('ACIONAVEL','FALSO_POSITIVO','SEM_ACAO_NECESSARIA')),
  descricao text,
  criado_em timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE plantao (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  plantonista_id uuid NOT NULL,
  inicio_em timestamptz NOT NULL, fim_em timestamptz,
  resumo_passagem jsonb, observacoes text,
  aceite_por uuid, aceite_em timestamptz,     -- quem assumiu o plantão seguinte
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE carteira_plantao (
  plantao_id uuid NOT NULL REFERENCES plantao(id),
  viagem_id uuid NOT NULL REFERENCES viagem(id),
  PRIMARY KEY (plantao_id, viagem_id)
);

-- ===================== Segurança e governança =====================
CREATE TABLE usuario (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nome text NOT NULL, login text NOT NULL UNIQUE,
  senha_hash text NOT NULL,                   -- Argon2id
  tipo text NOT NULL DEFAULT 'PESSOA' CHECK (tipo IN ('PESSOA','DISPOSITIVO')),
  perfil text NOT NULL CHECK (perfil IN ('VISUALIZADOR','PLANTONISTA','SUPERVISOR','GESTOR','ADMIN')),
  redes_permitidas cidr[],                    -- obrigatório para DISPOSITIVO (modo TV)
  falhas_login int NOT NULL DEFAULT 0, bloqueado_ate timestamptz,
  ativo boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE auditoria (                      -- append-only, encadeada por hash
  id bigserial PRIMARY KEY,
  ocorrido_em timestamptz NOT NULL DEFAULT now(),
  usuario_id uuid, acao text NOT NULL, entidade text, entidade_id text,
  antes jsonb, depois jsonb, ip inet,
  hash_anterior text, hash text NOT NULL
);
-- REVOKE UPDATE, DELETE, TRUNCATE ON auditoria FROM app_role;
-- trigger BEFORE INSERT: pg_advisory_xact_lock(<id>) para serializar, lê o hash anterior,
-- calcula hash = sha256(hash_anterior || campos) com pgcrypto; job diário verifica a cadeia.

CREATE TABLE parametro (                      -- versionado por vigência
  id bigserial PRIMARY KEY,
  chave text NOT NULL, valor jsonb NOT NULL,
  unidade text, descricao text,
  fundamento text,                            -- lei, norma ou decisão interna
  requer_validacao_juridica boolean NOT NULL DEFAULT false,
  validado_por text, validado_em date,
  vigente_desde timestamptz NOT NULL DEFAULT now(), vigente_ate timestamptz,
  alterado_por uuid, created_at timestamptz NOT NULL DEFAULT now(),
  EXCLUDE USING gist (chave WITH =, tstzrange(vigente_desde, vigente_ate) WITH &&)
);

CREATE TABLE regra_alerta (
  codigo text NOT NULL, versao int NOT NULL,
  ativa boolean NOT NULL DEFAULT true,
  severidade_inicial text NOT NULL,
  limites jsonb NOT NULL,                     -- ex.: {"atencao_min": 45, "critico_min": 120}
  escalonamento jsonb NOT NULL,               -- cadeia de níveis e tempos
  auto_resolve boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (codigo, versao)
);

-- ===================== Ingestão e infraestrutura =====================
CREATE TABLE execucao_ingestao (
  id bigserial PRIMARY KEY, fonte text NOT NULL,
  iniciado_em timestamptz NOT NULL, finalizado_em timestamptz,
  status text NOT NULL, lidos int, inseridos int, atualizados int, rejeitados int,
  marca_dagua jsonb, erro text, hash_arquivo text
);

CREATE TABLE staging_registro (
  id bigserial PRIMARY KEY,
  fonte text NOT NULL, chave_natural text NOT NULL,
  payload jsonb NOT NULL, hash_payload text NOT NULL,
  execucao_id bigint REFERENCES execucao_ingestao(id),
  recebido_em timestamptz NOT NULL DEFAULT now(), processado_em timestamptz,
  UNIQUE (fonte, chave_natural, hash_payload)
);

CREATE TABLE ingestao_rejeitado (
  id bigserial PRIMARY KEY,
  execucao_id bigint REFERENCES execucao_ingestao(id),
  fonte text NOT NULL, registro jsonb NOT NULL, motivo text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE outbox_evento (                  -- id = id do evento SSE (replay por Last-Event-ID)
  id bigserial PRIMARY KEY,
  tipo text NOT NULL,                         -- incidente.*, alerta.*, viagem.atualizada, conflito.*, sistema.*
  payload jsonb NOT NULL,
  criado_em timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE worker_heartbeat (
  id bigserial PRIMARY KEY,
  instancia text NOT NULL, ciclo text NOT NULL,
  iniciado_em timestamptz NOT NULL, finalizado_em timestamptz,
  duracao_ms int, status text NOT NULL, erro text
);
```

---

### 9. Estados da viagem em três eixos

#### 9.1 Eixo 1 — Fase (ciclo de vida)

```
(CT-e normal autorizado) ─► DOCUMENTADA ─► EM_TRANSITO ─► NO_DESTINO ─► ENTREGUE
PROGRAMADA ─► CARREGANDO ─┘   (só se houver fonte)
(qualquer fase não final) ─► CANCELADA   (CT-e cancelado sem movimento, ou decisão humana)
(DOCUMENTADA | EM_TRANSITO | NO_DESTINO) ─► ENTREGUE com chegada_fonte = PRESUMIDA  (resolução de conflito)
```

- `DOCUMENTADA` é o gatilho: grava `inicio_em`, o snapshot de parâmetros, `prazo_contratual_em`, roda a conformidade pré-viagem e gera `INICIO_ACOMPANHAMENTO`.
- `EM_TRANSITO`: saída da geocerca de origem **ou** deslocamento ≥ `<SAIDA_DESLOCAMENTO_MIN_KM>` confirmado por pelo menos `<SAIDA_POSICOES_CONFIRMACAO>` posições consecutivas (evita disparo por ruído de GPS); ou saída manual.
- `NO_DESTINO`: entrada na geocerca da **última** entrega, encerramento do MDF-e ou baixa manual. Entre entregas a viagem segue `EM_TRANSITO` e cada `entrega` tem seu status.
- `ENTREGUE`: fim da descarga ou baixa.

#### 9.2 Eixo 2 — Movimento (derivado a cada ciclo)

`EM_MOVIMENTO` · `PARADO` (parada detectada pela §10.6) · `SEM_SINAL` (sem posição há > `<SEM_SINAL_MIN>`) · `DESCONHECIDO` (viagem sem rastreador vinculado).

#### 9.3 Eixo 3 — Situação do prazo (com histerese)

- `NO_PRAZO` → `EM_RISCO` quando `eta_p80 > prazo_contratual − <MARGEM_RISCO_H>`.
- `EM_RISCO` → `NO_PRAZO` só quando `eta_p80 < prazo_contratual − <MARGEM_RISCO_H> − <HISTERESE_RISCO_H>` por `<CICLOS_CONFIRMACAO>` ciclos seguidos.
- `ATRASADA` quando `agora > prazo_contratual` e não chegou. Não volta.
- Cor do painel: **verde** = `NO_PRAZO`; **amarelo** = `EM_RISCO` com `eta_p50 ≤ prazo`; **vermelho** = `ATRASADA` ou `eta_p50 > prazo`. Sempre com ícone + texto, nunca só cor.
- O relatório mostra também o **atraso imputável**: chegada (ou agora) além do `prazo_ajustado_em`.

#### 9.4 Regras de abertura sem perda (RF-17)

Ao receber um CT-e normal autorizado:
1. Já existe viagem com esse CT-e ⇒ idempotente, nada muda.
2. Vínculo resolvido e **veículo sem viagem ativa** ⇒ cria a viagem.
3. Veículo **com viagem ativa**:
   - se a viagem ativa está `NO_DESTINO` ou tem última posição dentro da geocerca de destino há mais de `<FECHAMENTO_PRESUMIDO_H>` ⇒ fecha como `ENTREGUE` com `chegada_fonte = PRESUMIDA`, registra evento, cria a nova;
   - caso contrário ⇒ conflito `VEICULO_COM_VIAGEM_ABERTA` (CRÍTICO), com o CT-e guardado e visível na fila de conflitos.
4. Vínculo não resolvido ⇒ conflito `CTE_SEM_VEICULO` (CRÍTICO).

Transições ficam **somente no domínio** (`Viagem.mudar_fase(nova, motivo, autor)`), validadas, registradas em `evento_viagem` e na outbox. Transição inválida lança exceção de domínio.

---

### 10. Motor de jornada, prazo e alertas

#### 10.1 Ciclo

A cada `<CICLO_CALCULO_SEGUNDOS>` (60), o worker:
1. Grava heartbeat de início.
2. Para cada viagem ativa: atualiza a última posição e `dados_defasados`; se chegaram posições com `registrado_em` anterior ao último ciclo, **reprocessa a janela afetada**.
3. Detecta, encerra e classifica paradas (§10.6).
4. Atualiza o relógio de jornada (§10.3), o ETA (§10.4), o prazo ajustado e os três eixos.
5. Avalia as regras de alerta (§10.7).
6. Grava tudo + outbox na mesma transação; `NOTIFY`.
7. Grava heartbeat de fim com duração.

#### 10.2 Tempo orçado × extraordinário

- `prazo_contratual_em = inicio_em + sla_horas + tolerancia_horas` (valores do snapshot).
- `prazo_ajustado_em = prazo_contratual_em + Σ horas das paradas EXTRAORDINARIA_JUSTIFICADA`.
- Descansos e pausas legais **dentro do orçamento da rota** (`rota.sla_viavel`, §10.8) são `ORCADA`.
- Descanso legal **além do orçamento** é `EXTRAORDINARIA_JUSTIFICADA` (motivo `DESCANSO_INTERJORNADA`) **com `causa_parada_id`** apontando para a parada que consumiu a jornada; ele herda a categoria da causa. Ex.: 4 h de `FILA_CLIENTE` justificada que forçam um segundo descanso de 11 h ⇒ as 11 h também são justificadas.

#### 10.3 Relógio de jornada do motorista

Estado mantido por viagem em `viagem_calculo.jornada_estado`:
- `direcao_continua_min` desde a última pausa ≥ `<PAUSA_DIRECAO_MIN>`;
- `direcao_desde_ultimo_descanso_min` e `trabalho_na_jornada_min` (direção + **tempo de espera**, conforme `TEMPO_ESPERA_CONTA_JORNADA`);
- `inicio_jornada_em`, `ultimo_descanso_interjornada_fim_em`, `refeicao_feita`;
- `jornada_inicial_incerta` (bool).

Entrada: posições (movimento) e paradas classificadas. Para o tempo **antes** do CT-e (carregamento), usar o horário de chegada na base se alguma fonte tiver; senão aplicar `<JORNADA_CONSUMIDA_NO_INICIO_H>` e marcar `jornada_inicial_incerta = true`, o que faz o ETA usar a hipótese mais conservadora.

O relógio é um **indicador operacional**, não prova legal; a prova é o registrador de tempo de direção do veículo (CONTRAN 525/2015). A tela deixa isso claro.

#### 10.4 ETA por simulação de jornada

```python
def simular_eta(agora, km_restantes, jornada, vel_kmh, params, passo_min=15):
    """Avança no tempo inserindo pausas, refeição e descanso de 11 h no primeiro
    momento em que a lei exigir. Determinística e sem efeitos colaterais."""
    t, km, j = agora, km_restantes, jornada.copia()
    while km > 0:
        if j.trabalho_na_jornada_min >= params.jornada_max_min:       # 8 h + extras
            t += params.descanso_interjornada; j.nova_jornada(); continue
        if j.precisa_refeicao(params):
            t += params.refeicao; j.registrar_refeicao(); continue   # coincidência com a pausa de direção: parâmetro a validar com o jurídico
        if j.direcao_continua_min >= params.direcao_continua_max_min:
            t += params.pausa_direcao; j.zerar_direcao_continua(); continue
        dt = min(passo_min, j.minutos_ate_proximo_limite(params), km / vel_kmh * 60)
        km -= vel_kmh * dt / 60; t += minutes(dt); j.acumular_direcao(dt)
    return t
```

- `km_restantes`: projeção da posição no **corredor** da rota (`ST_LineLocatePoint`) quando houver; senão distância geodésica × `fator_sinuosidade`.
- **ETA P50** usa `velocidade_p50_kmh` da rota (ou média móvel da velocidade em movimento da própria viagem nas últimas `<JANELA_VELOCIDADE_H>` h, se houver amostra suficiente); **ETA P80** usa `velocidade_p20_kmh`. Fallbacks: parâmetro `<VELOCIDADE_PADRAO_KMH>`.
- Se houver pontos de parada autorizados no corredor, a simulação antecipa a pausa para o último ponto alcançável antes do limite (insumo da regra `APROXIMANDO_LIMITE_DIRECAO`).
- `degrau_previsto = true` quando a simulação exige mais descansos de 11 h do que o orçamento da rota.
- **Sem GPS (`SO_TEMPO`)**: `eta_p50 = inicio + quantil 50% do lead time histórico da rota condicionado a lead time > tempo já decorrido` (idem P80). Exibir "ETA estimado sem GPS".

#### 10.5 Estado de movimento e dados defasados

`dados_defasados = agora − ultima_posicao_em > <SEM_SINAL_MIN>` **ou** a fonte está marcada como fora do ar. Viagem com dados defasados mostra o selo e não dispara regras que dependem de GPS (exceto `SEM_SINAL`).

#### 10.6 Detecção e classificação de paradas

**Detecção (stay-point com histerese):** uma parada começa quando as posições ficam dentro de um raio de `<PARADA_RAIO_M>` por pelo menos `<PARADA_MIN_MINUTOS>` (15), com velocidade ≈ 0 ou ignição desligada; termina quando o veículo sai do raio por `<SAIDA_PARADA_POSICOES>` posições seguidas. Ruído isolado não encerra nem inicia parada.

**Classificação automática**, nesta ordem (a primeira que se aplicar vence):
1. **Macro do rastreador** dentro da parada (se existir) ⇒ motivo da macro.
2. **Local cadastrado** (`ST_DWithin`): cliente ⇒ `FILA_CLIENTE`/`DESCARGA`; base de origem após o CT-e ⇒ `ESPERA_ORIGEM`; posto fiscal ⇒ `FISCALIZACAO`; posto ⇒ `ABASTECIMENTO`/`REFEICAO` conforme duração.
3. **Regra de jornada:** parada ≥ `DESCANSO_INTERJORNADA_H` após jornada cheia ⇒ `DESCANSO_INTERJORNADA`; parada ≥ `PAUSA_DIRECAO_MIN` após ≥ `<PAUSA_JANELA_MIN>` de direção ⇒ `PAUSA_DIRECAO`. Categoria `ORCADA` se dentro do orçamento (§10.2).
4. Nenhuma ⇒ `PENDENTE` para o plantonista.

Toda classificação automática pode ser revista por pessoa, com auditoria. `FILA_CLIENTE`, `ESPERA_ORIGEM` e `DESCARGA` contam como **tempo de espera** no relógio de jornada.

**Desvio de rota (C):** `ST_Distance(posição, corredor) > corredor_buffer_km` por `<DESVIO_POSICOES>` posições seguidas.

#### 10.7 Regras de alerta, ciclo de vida e incidentes

| Regra | Escopo | Condição (valores iniciais) | Severidade | Auto-resolve |
|---|---|---|---|---|
| `INICIO_ACOMPANHAMENTO` | viagem | Entrou em `DOCUMENTADA` | INFO | sim |
| `CONFLITO_VINCULO` | documento | Qualquer conflito da §9.4 | CRÍTICO | não |
| `CANCELAMENTO_COM_MOVIMENTO` | viagem | CT-e cancelado com viagem já em movimento | CRÍTICO | não |
| `CONFORMIDADE_VENCIDA` | viagem | Item vencido no gatilho | CRÍTICO | não |
| `CONFORMIDADE_A_VENCER` | viagem | Vence em < `<CONFORMIDADE_AVISO_DIAS>` | ATENÇÃO | sim |
| `SEM_SAIDA_APOS_DOC` | viagem | `DOCUMENTADA` há > 60 min | ATENÇÃO | sim |
| `PARADA_PENDENTE` | viagem | Parada `PENDENTE` > 45 min; CRÍTICO após 120 min | ATENÇÃO → CRÍTICO | ao classificar |
| `APROXIMANDO_LIMITE_DIRECAO` | viagem | Direção contínua ≥ 300 min; sugere o próximo ponto autorizado | INFO | sim |
| `DIRECAO_CONTINUA_EXCEDIDA` | viagem | Direção contínua > `DIRECAO_CONTINUA_MAX_MIN` | CRÍTICO (segurança) | não |
| `DEGRAU_JORNADA` | viagem | `degrau_previsto` passou a `true` | ATENÇÃO | sim |
| `RISCO_ATRASO` | viagem | Situação → `EM_RISCO` | ATENÇÃO | sim |
| `ATRASO_PROVAVEL` | viagem | `eta_p50 > prazo_contratual` | CRÍTICO | sim |
| `PRAZO_ESTOURADO` | viagem | `agora > prazo_contratual` | CRÍTICO | não |
| `SEM_SINAL` | viagem | Sem posição > 30 min; CRÍTICO após 90 min | ATENÇÃO → CRÍTICO | sim |
| `PARADA_LOCAL_NAO_AUTORIZADO` (S) | viagem | Parada > `<PARADA_NAO_AUTORIZADA_MIN>` fora de local autorizado para produtos perigosos | ATENÇÃO | sim |
| `DESVIO_ROTA` (C) | viagem | §10.6 | ATENÇÃO | sim |
| `CHEGADA_DESTINO` | viagem | Entrou na geocerca de destino | INFO | sim |
| `PERMANENCIA_DESTINO` | viagem | No destino há > `<PERMANENCIA_DESTINO_H>` sem baixa | ATENÇÃO | ao dar baixa |
| `EMERGENCIA` | viagem | Botão de pânico ou registro manual | CRÍTICO, fura a fila, som contínuo | não |
| `FONTE_DEFASADA` | fonte | Última leitura bem-sucedida > `<FONTE_DEFASADA_MIN>` | ATENÇÃO → CRÍTICO | sim |
| `MOTOR_PARADO` | sistema | Sem heartbeat por 3 ciclos (detectado pela API e pelo watchdog) | CRÍTICO | sim |
| `SLA_ABAIXO_DO_LEGAL` | rota | SLA < mínimo legal da calculadora | CRÍTICO | ao corrigir |

**Ciclo de vida (substitui o `chave_dedup` da v1):**
- Existe no máximo **um alerta aberto por (regra, escopo)** (índice único parcial).
- Condição verdadeira e sem alerta aberto ⇒ abre. Condição continua ⇒ atualiza `ultima_avaliacao_em`; se cruzou o limite de severidade, **sobe a severidade no mesmo registro** e registra evento.
- Condição falsa por `<CICLOS_CONFIRMACAO>` ciclos ⇒ `condicao_ativa = false`; se a regra tem `auto_resolve`, resolve com tratativa do sistema; senão espera a pessoa.
- **Adiar** (`ADIADO`) exige motivo e prazo (`adiado_ate` ≤ `<ADIAMENTO_MAX_H>`); ao vencer, volta a `ABERTO`.
- Resolvido e a condição volta ⇒ abre **novo** alerta (histórico preservado).

**Incidente:** todo alerta de viagem se liga ao incidente aberto da viagem (cria um se não houver). O plantonista trabalha o incidente; um ACK no incidente reconhece todos os alertas abertos dele naquele momento, registrando o ACK em cada um. `EMERGENCIA` abre incidente próprio do tipo `EMERGENCIA`.

**Escalonamento:** cadeia em `regra_alerta.escalonamento` (ex.: plantonista → supervisor em `<ESCALONAMENTO_MIN>` (15) → gestor em mais 15). Alerta crítico sem plantão aberto escala imediatamente.

**Orçamento de alertas:** o relatório semanal mostra, por regra, a **taxa acionável** (tratativas `ACIONAVEL` ÷ alertas). Regra abaixo de `<TAXA_ACIONAVEL_MIN>` entra na pauta da revisão semanal.

#### 10.8 Calculadora de SLA viável (por rota)

Entradas: `distancia_km`, `velocidade_p50_kmh` e `velocidade_p20_kmh`, parâmetros legais vigentes, tempo médio de espera na origem (histórico). Saída em `rota.sla_viavel`:
- `lead_time_minimo_legal_h` (simulação da §10.4 a partir de jornada zerada, com P50 e com P20);
- `jornadas` e `descansos_interjornada` previstos (o **orçamento**);
- `folga_ate_degrau_h`: quanto de espera na origem cabe antes de forçar mais um descanso de 11 h;
- `sla_sugerido_h`: P80 do lead time histórico das viagens sem extraordinário.

Regras: SLA < mínimo legal com P20 ⇒ salvar só com justificativa + `SLA_ABAIXO_DO_LEGAL`. SLA > P80 histórico × `<FATOR_SLA_FROUXO>` ⇒ sugestão de revisão no relatório semanal.

---

### 11. Relatórios e KPIs

Por período, rota, cliente, veículo, motorista (perfil GESTOR) e plantão. Export PDF, XLSX e CSV.

#### 11.1 KPIs

| KPI | Fórmula |
|---|---|
| **OTD contratual (%)** | viagens entregues com `chegada_em ≤ prazo_contratual_em` ÷ viagens entregues |
| **OTD ajustado (%)** | idem com `prazo_ajustado_em` — mede o que é gerenciável |
| **Lead time** (média, P50, P80, P90) | `chegada_em − inicio_em` |
| **Desvio vs SLA (h)** | lead time − SLA do snapshot |
| **Horas por categoria por viagem** | soma de paradas por categoria (§2.2) |
| **Pareto de causas** | horas extraordinárias e não justificadas por motivo |
| **Cobertura de classificação (%)** | horas de parada classificadas ÷ horas de parada (Pareto só é confiável acima de `<COBERTURA_MIN>`) |
| **Qualidade da baixa** | média e P90 de `baixa_registrada_em − chegada_em` (geocerca) |
| **MTTA / MTTR** | média de `reconhecido_em − aberto_em` / `resolvido_em − aberto_em`, por severidade |
| **Taxa acionável por regra** | tratativas `ACIONAVEL` ÷ alertas da regra |
| **Antecedência do aviso** | horas entre o primeiro `EM_RISCO` e o estouro, nas viagens que atrasaram |
| **Erro do ETA** | erro absoluto médio do `eta_p50` aos 25%, 50% e 75% do percurso |
| **Conflitos** | quantidade e tempo médio até resolução |
| **Ganho do projeto** | lead time e OTD vs **mesmo período do ano anterior** (linha de base da Fase 0), por rota |

#### 11.2 Cascata do lead time (RF-19)

Por viagem e agregada por rota/período: **pátio de origem** (CT-e → saída) → **direção** → **paradas orçadas** → **extraordinárias justificadas** (por motivo) → **não justificadas** → **pendentes** → **destino** (chegada → entrega). A soma dos segmentos tem de bater com o lead time; teste obrigatório.

#### 11.3 Relatórios gerados

- **Passagem de plantão** (no fechamento): incidentes abertos, viagens em risco, conflitos, tratativas do turno, pendências; com aceite de quem assume.
- **Semanal de melhoria (PDCA / ISO 9001):** top 5 causas por horas, rotas com SLA fora da faixa viável, regras com baixa taxa acionável, qualidade da baixa, ações corretivas registradas e o status delas.

Cada KPI tem teste com dados fixos e resultado conhecido.

---

### 12. Segurança, LGPD e auditoria

#### 12.1 Autenticação e acesso
- Argon2id; sessão em cookie `HttpOnly`/`Secure`/`SameSite=Strict` com expiração deslizante de `<SESSAO_MIN>`; token CSRF (double-submit) em toda requisição que altera dados. O SSE usa o mesmo cookie.
- **RBAC:**
  - VISUALIZADOR (modo TV): só painel, sem ações, sem dados pessoais além do primeiro nome do motorista.
  - PLANTONISTA: painel, incidentes, alertas, paradas, conflitos, plantão.
  - SUPERVISOR: + escalonamentos, reabrir alertas, decidir contestação, relatórios.
  - GESTOR: + relatórios completos, KPIs por motorista, exportações.
  - ADMIN: + cadastros, regras, parâmetros, usuários, ingestão.
- Conta `DISPOSITIVO` só entra a partir de `redes_permitidas`.
- Rate limit no login; bloqueio após 5 tentativas por `<BLOQUEIO_LOGIN_MIN>`.
- `/api/docs` só para ADMIN.

#### 12.2 Auditoria e segredos
- Auditoria de toda escrita (quem, quando, antes/depois, IP), append-only, encadeada por hash, verificada diariamente; a role da aplicação não tem `UPDATE/DELETE/TRUNCATE` nela.
- Segredos só em `.env` (fora do Git): credenciais das fontes, `CPF_PEPPER`, chave de sessão. `.env.example` versionado.
- HTTPS interno (Caddy com CA interna). Logs JSON com rotação, sem CPF nem telefone.

#### 12.3 LGPD
- `docs/LGPD.md`: finalidade e **base legal por tratamento** (ex.: controle de jornada — obrigação legal; acompanhamento da viagem e segurança da carga — execução de contrato/legítimo interesse; a definir com o DPO).
- Recomendado: **relatório de impacto** (RIPD) pelo monitoramento de localização de empregados.
- CPF: HMAC + 2 últimos dígitos; telefone visível só a PLANTONISTA+; acesso a dados pessoais registrado.
- Retenção de posições `<RETENCAO_POSICOES_DIAS>` (180) por descarte de partição.
- **Art. 20:** se as horas não justificadas forem usadas em avaliação, o motorista (via RH) pode contestar a classificação; a decisão é de uma pessoa e fica registrada (RF-27). Nenhuma sanção com base só no dado do sistema.

#### 12.4 Backup
`pg_dump` diário com retenção de 30 dias, cópia fora do servidor, **restauração testada todo mês** e registrada no runbook.

---

### 13. Contrato da API (REST + SSE)

Prefixo `/api/v1`. Erros em RFC 9457 (Problem Details). Paginação por cursor. `ETag`/`version` nos recursos editáveis.

```
POST   /auth/login          POST /auth/logout          GET /auth/me
GET    /viagens?fase=&situacao=&movimento=&rota=&q=&cursor=
GET    /viagens/{id}                       # dados + cálculo + KPIs
GET    /viagens/{id}/timeline              # três eixos, documentos, paradas, alertas, tratativas
GET    /viagens/{id}/cascata               # segmentos do lead time
GET    /viagens/{id}/posicoes?desde=
PATCH  /viagens/{id}/fase                  # baixa/saída manual (motivo obrigatório, If-Match)
POST   /paradas/{id}/classificar           # categoria + motivo + observação
POST   /paradas/{id}/contestacoes          POST /contestacoes/{id}/decidir
GET    /incidentes?status=&tipo=&plantao=&minha_carteira=
POST   /incidentes/{id}/reconhecer         POST /incidentes/{id}/resolver
GET    /alertas?status=&severidade=&regra=
POST   /alertas/{id}/reconhecer            POST /alertas/{id}/tratativas
POST   /alertas/{id}/adiar                 POST /alertas/{id}/resolver
GET    /conflitos?status=                  POST /conflitos/{id}/resolver
POST   /emergencias                        # registro manual
GET    /plantoes/atual    POST /plantoes/abrir    POST /plantoes/{id}/fechar    POST /plantoes/{id}/aceitar
GET    /plantoes/{id}/passagem
GET    /dashboard/resumo                   # contadores por eixo + conflitos + fontes
GET    /relatorios/analitico?de=&ate=&agrupar=&formato=json|pdf|xlsx|csv
GET    /relatorios/semanal?semana=
CRUD   /admin/rotas  /admin/locais  /admin/veiculos  /admin/motoristas  /admin/usuarios
GET    /admin/rotas/{id}/sla-viavel
GET/POST /admin/parametros                 # novo valor = nova vigência; nunca sobrescreve
GET/POST /admin/regras                     # nova versão de regra
GET    /admin/ingestao/execucoes           POST /admin/ingestao/{fonte}/executar
POST   /admin/backtest                     # roda o backtest sobre data/backtest
GET    /stream/eventos                     # SSE; aceita Last-Event-ID
GET    /health                             # liveness/readiness, idade do último dado por fonte, último heartbeat
```

Eventos SSE: `incidente.criado|atualizado`, `alerta.criado|atualizado`, `viagem.atualizada`, `conflito.criado|resolvido`, `sistema.fonte_defasada`, `sistema.motor_parado`.

---

### 14. Ingestão (adapters)

```python
class SourceAdapter(Protocol):
    nome: str
    def extrair(self, marca_dagua: MarcaDagua | None) -> Iterable[RegistroBruto]: ...
    def normalizar(self, r: RegistroBruto) -> RegistroCanonico: ...
    def nova_marca_dagua(self, lidos: Sequence[RegistroBruto]) -> MarcaDagua: ...
```

- Fluxo único: **extrair → `staging_registro` → validar (Pydantic) → upsert idempotente** pela chave natural (chave de acesso, placa, `(veiculo, registrado_em, fonte)`). Rejeitados vão para `ingestao_rejeitado` com motivo.
- **TTL (prioridade máxima — é o gatilho):** intervalo `<INTERVALO_TTL_MIN>` (2). Marca d'água por data/hora de autorização **com janela de sobreposição** de `<SOBREPOSICAO_TTL_MIN>` (relê os últimos minutos a cada leitura), porque registros podem chegar com hora antiga (contingência, commit tardio). Usuário de banco **somente leitura**. Ler também cancelamentos e, se existir, MDF-e e encerramentos.
- **Rastreador:** conforme a Fase 0 (API, banco ou export). Gravar `registrado_em` (equipamento) e `recebido_em`; aceitar posições fora de ordem e acionar o reprocessamento da §10.1. Ler macros e botão de pânico se houver.
- **Planilha:** pasta monitorada ou caminho de rede. **Nunca mover, renomear ou travar o arquivo original**: copiar para `data/entrada/planilha/AAAA-MM-DDTHHMM_<hash>.xlsx`, processar a cópia, só se o hash mudou. Abrir em modo somente leitura.
- Normalizar placas (maiúsculas, sem hífen, padrão antigo e Mercosul), municípios (código IBGE) e fusos.
- Tela web sem export nem API ⇒ **pare e reporte**.
- Fonte fora do ar ⇒ registra em `execucao_ingestao`, marca `dados_defasados`, alerta `FONTE_DEFASADA`, faixa no painel; **nunca derruba o sistema**.

---

### 15. Front-end — requisitos mínimos (design livre)

1. **Painel principal (modo sala/TV):** um cartão por viagem ativa, ordenado por gravidade (emergência > atrasada > em risco > sem sinal > no prazo); em cada cartão, os três eixos com ícone + texto, % do SLA consumido, ETA P50 e prazo; contadores; **fila de incidentes** em tempo real com som opcional para crítico e som contínuo para emergência; **faixas de sistema** ("fonte TTL defasada há 12 min", "motor parado há 4 min").
2. **Detalhe da viagem:** dados, barra de progresso do SLA com marcas do prazo contratual e ajustado, ETA P50/P80, **cascata do lead time**, mapa offline, linha do tempo, classificar parada, relógio de jornada (com aviso de que é indicador, não prova legal).
3. **Central de incidentes e alertas:** filtrar, reconhecer, tratar, adiar e resolver em até 3 cliques; resultado da tratativa obrigatório.
4. **Fila de conflitos:** resolver vínculo, fechar viagem presumida ou descartar com motivo.
5. **Plantão:** abrir, fechar, carteira, passagem com aceite, imprimir.
6. **Relatórios:** filtros, cascata agregada, Pareto, KPIs, exportações.
7. **Admin:** rotas com calculadora de SLA viável, locais (mapa), parâmetros com vigência e selo de validação jurídica, regras, usuários, saúde das fontes, backtest.

Acessível (contraste AA, nunca só cor), responsivo, **sem dependência de internet externa** (nada de CDN; tiles PMTiles locais).

---

### 16. Processo e fases

**Papéis:** Product Owner = gestor que encomendou; Scrum Master = o usuário que opera este prompt; Time = você (Claude) + quem revisar. **Sprints de 1 semana.** Artefatos em `scrum/` (`product_backlog.md`, `sprint_N.md` com meta, itens, burndown simples, review e retrospectiva).

**Definition of Ready:** história com critério de aceite testável, dados de origem mapeados, dependências resolvidas.
**Definition of Done:** código revisado, testes passando (domínio ≥ 80%), lint/type-check ok, migração criada, documentação e rastreabilidade RF → teste atualizadas, demonstrável.

| Fase | Meta | Saída | Gate (parar e validar) |
|---|---|---|---|
| **0 – Descoberta** | Entender as fontes, achar o vínculo CT-e → veículo, medir a linha de base, testar a hipótese da §2.1 | Entregáveis da §3.5 | Usuário valida dicionário, vínculo, linha de base e pendências |
| **1 – Torre Mínima** | Valor em produção cedo, só com o TTL | Adapter TTL; abertura automática com fila de conflitos (RF-02, 17, 18); prazo contratual; ETA modo `SO_TEMPO`; painel simples (atualização por polling de 30 s até o SSE da Fase 2) + modo TV; 4 alertas (`INICIO_ACOMPANHAMENTO`, `CONFLITO_VINCULO`, `RISCO_ATRASO` por tempo, `PRAZO_ESTOURADO`); baixa manual; login simples; Docker Compose básico | Plantonistas usam a torre mínima em paralelo ao processo atual e confirmam que 100% dos CT-es aparecem (como viagem ou conflito) |
| **2 – Fundação** | Robustez | RBAC completo, auditoria encadeada, HTTPS, CSRF, outbox + SSE com replay, worker com trava, heartbeat (RF-28), particionamento, backup testado, CI local | Teste de falha: matar worker, derrubar fonte, restaurar backup |
| **3 – GPS e paradas** | Medir onde o tempo vai | Adapter do rastreador (+macros), PostGIS, locais, geocercas, detecção e classificação de paradas, cascata (RF-19), qualidade da baixa (RF-24), multi-entrega e composição (RF-26), mapa offline | Cascata de 10 viagens reais conferida com o plantão |
| **4 – Motor de prazo** | Prever e alertar com precisão | Relógio de jornada, ETA por simulação, três eixos com histerese, todas as regras da §10.7, incidentes, escalonamento, conformidade (RF-22), emergência (RF-23), backtest (RF-25) | **Parâmetros legais validados** + backtest aprovado com metas de antecedência e ruído definidas com o usuário |
| **5 – Plantão e gestão** | Operação e melhoria | Plantão com carteira e aceite, relatórios e KPIs, semanal PDCA, admin, calculadora de SLA (RF-20), contestação (RF-27) | KPIs conferidos contra SQL de referência |
| **6 – Homologação e implantação** | Produção local | Operação paralela com plantonistas reais, calibração de parâmetros, conferência da norma ANTT vigente, runbook, manual do plantonista | 100% das viagens com CT-e no painel; todo alerta crítico com ACK |

---

### 17. Testes e critérios de aceite

#### 17.1 Unitários e de propriedade (domínio)
- Os três eixos: todas as transições válidas e inválidas; **Hypothesis** gera sequências aleatórias de eventos e verifica invariantes (ex.: viagem `ENTREGUE` nunca volta; uma viagem ativa por tração; soma da cascata = lead time).
- Relógio de jornada e `simular_eta` com relógio congelado (**time-machine**): casos com e sem degrau, espera na origem, jornada inicial incerta.
- Cada regra de alerta: abrir, manter, subir severidade, auto-resolver, adiar, reabrir.
- Classificação de paradas na ordem da §10.6; categoria herdada do descanso induzido.
- Cada KPI com dados fixos.

#### 17.2 Integração e contrato
- Ingestão ponta a ponta com fixtures anonimizadas das fontes reais, incluindo CT-e complementar, substituto, cancelado com e sem movimento, contingência, posições fora de ordem.
- Cada adapter contra amostras reais (testes de contrato).
- API com banco de teste (PostGIS em container).
- SSE: desconectar e reconectar com `Last-Event-ID` sem perder evento.

#### 17.3 Simulador
`tools/simular_viagem.py` gera viagens Candeias → LEM com posições sintéticas e cenários: no prazo, espera longa na origem (degrau), parada pendente, sem sinal, emergência, CT-e sem vínculo, viagem anterior sem baixa.

#### 17.4 Backtest (RF-25)
`tools/backtest.py` reexecuta o motor ciclo a ciclo sobre `data/backtest/` com relógio simulado e mede: antecedência do primeiro aviso nas viagens que atrasaram, precisão e cobertura de `ATRASO_PROVAVEL`, alertas por viagem, erro do ETA aos 25/50/75%. Saída em `docs/BACKTEST.md`. O resultado tem de ser **determinístico** (mesma entrada, mesma saída).

#### 17.5 Carga e falha
300 viagens ativas, 6 meses de posições: ciclo < 10 s, painel < 2 s. Fonte fora do ar, worker morto, banco reiniciado: sistema degrada sem cair e mostra o estado.

#### 17.6 Aceite do projeto
Em homologação: **100% dos CT-es autorizados aparecem como viagem ou conflito**, todo alerta crítico tem ACK registrado, e a cascata explica ao menos `<COBERTURA_MIN>` das horas de parada.

---

### 18. Implantação local

- `deploy/docker-compose.yml` com `db` (imagem PostgreSQL 16 + PostGIS 3), `api`, `worker`, `proxy`; volumes persistentes; `restart: unless-stopped`; healthchecks (o do worker lê o heartbeat).
- `deploy/watchdog`: script agendado fora dos containers que confere o heartbeat e o `/health` e avisa o supervisor se a torre parar (e-mail/Teams quando ligado).
- Tiles: `data/tiles/bahia.pmtiles` servido pelo Caddy; `tools/gerar_pmtiles.md` explica como gerar o arquivo a partir de um extrato OSM.
- Roteiro alternativo Windows: PostgreSQL + PostGIS nativos, API e worker como serviços via NSSM, Caddy como serviço.
- `docs/RUNBOOK.md`: subir, parar, atualizar, restaurar backup (com registro mensal), trocar parâmetro (nova vigência), o que fazer se uma fonte cair, o que fazer se o motor parar, como resolver conflitos em massa.
- `docs/MANUAL_PLANTONISTA.md`: uma página, linguagem simples, com prints: ler o cartão, tratar incidente, classificar parada, resolver conflito, passar o plantão, o que fazer em emergência.

---

### 19. Primeira ação agora

1. Liste os arquivos disponíveis nesta pasta e identifique as fontes.
2. Execute a **Fase 0** completa (§3.5), com foco nas três perguntas bloqueantes:
   - como o TTL liga o CT-e à placa e ao motorista, e de qual campo sai a data/hora de **autorização** do CT-e;
   - se a empresa emite e encerra MDF-e nas viagens intraestaduais;
   - qual é o rastreador, a frequência das posições e se há macros.
3. Me apresente: dicionário de dados resumido, o vínculo CT-e → veículo, a linha de base de lead time por rota (P50/P80/P90 e por mês), o resultado do teste da hipótese (§2.1), a matriz de parâmetros legais para o jurídico e a lista de pendências em ordem de prioridade.
4. **Aguarde minha validação** antes de iniciar a Fase 1.

---

### Apêndice A — Glossário

- **CT-e:** Conhecimento de Transporte eletrônico. Sua autorização é o gatilho da viagem.
- **MDF-e:** Manifesto de Documentos Fiscais eletrônico. Traz veículo, reboques, condutor e os documentos da carga; é encerrado ao fim do percurso.
- **MOPP:** curso obrigatório para motoristas de produtos perigosos (tem validade).
- **CIV / CIPP:** certificados de inspeção do veículo/equipamento para produtos perigosos (lista e validade confirmadas pelo SSMA).
- **Nº ONU / classe de risco:** identificação do produto perigoso.
- **Geocerca:** área ao redor de um local; entrar ou sair dela gera evento.
- **Stay-point:** técnica que detecta parada por raio + tempo, imune a ruído de GPS.
- **Corredor:** linha da rota usada para medir distância restante e desvio.
- **P50 / P80:** valor que 50% / 80% das observações não ultrapassam.
- **Degrau de 11 h:** salto no lead time quando a direção restante não cabe na jornada e exige mais um descanso de 11 h.
- **Tempo orçado / extraordinário:** tempo já previsto no SLA / tempo fora do previsto, que pode ser justificado ou não.
- **Outbox:** tabela onde mudanças são gravadas junto com os dados, para serem publicadas depois sem risco de perda.
