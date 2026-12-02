# Testes realizados (e o que não foi testado)

Data de referência: 02/12/2026. Ambiente: Ubuntu 24.04, PostgreSQL 16 + PostGIS 3, Python 3.13 (testes) / 3.12 (contêiner), Chromium headless.

## Automatizados — `tools/ci_local.sh` (142 testes, ~1 min)
- **Lint** (ruff) e **tipos** (`mypy --strict`) no domínio.
- **Unitários/propriedade** (Hypothesis): geometria; detecção de paradas (ruído, lacunas, fora de ordem); classificação; descanso induzido;
  cascata (a soma dos segmentos é sempre o lead time); jornada; ETA (determinístico, nunca antes da física, monótono); conformidade; alertas (ciclo de vida,
  adiar, tratativa); incidentes; escalonamento; emergência. Cobertura do domínio: **99,5%**.
- **Integração com PostgreSQL+PostGIS reais**: abertura de viagem por tipo de CT-e (normal, complementar, substituto, cancelado, contingência), fila de
  conflitos, idempotência, snapshot de parâmetros, ingestão de posições, partições, paradas, posição antiga que chega tarde (reprocessa sem duplicar),
  multi-entrega/bitrem, qualidade da baixa, outbox/SSE com replay e entrega ao vivo, líder único do worker, heartbeat/motor parado, fonte fora do ar,
  auditoria encadeada (detecta adulteração; app não altera nem apaga), RBAC, CSRF, bloqueio de login, sessão persistente, conta de dispositivo por rede,
  incidentes, escalonamento com relógio simulado, emergência (pânico e manual), parâmetros por vigência, backtest (determinístico).

## Manuais, em ambiente real
- **Docker Compose completo** (db + migrar + api + worker + Caddy HTTPS): subiu, saudável, login por HTTPS, SSE através do proxy, ACK com CSRF, troca de senha
  pela CLI, `down`/`up` mantendo os dados, backup + restauração + verificação da cadeia de auditoria.
- **Instalação sem Docker** (`instalar_sem_docker.sh`, sem systemd): venv, banco, migração, semeadura, API e worker respondendo; segunda execução idempotente.
- **Worker**: dois processos, só um trabalha; matei o líder e o reserva assumiu; sem workers o `/health` marca o motor como parado.
- **Painel no Chromium**: login, tabela, incidentes, faixas, detalhe com mapa (WebGL), ACK e baixa pela interface, conta somente leitura sem botões.

## NÃO testado
- Dados reais (TTL, rastreador, planilha): **nada foi testado com dados reais**.
- Carga: só ~10 veículos. As metas de 300 veículos/painel < 2 s/ciclo < 10 s com 6 meses de posições **não foram medidas**.
- Serviços systemd do script sem Docker; Windows; HTTPS por IP/nome interno; navegadores além do Chromium; telas pequenas/celular.
- Som da emergência (WebAudio) — implementado, mas não ouvido; leitores de tela/acessibilidade.
- Restauração de desastre ponta a ponta; reinício do PostgreSQL sob carga; falha de disco cheio.
- Segurança: OWASP ASVS e teste de intrusão não executados.
- Latência "alerta no painel em ≤ 5 s": o SSE entrega em segundos nos testes, mas não houve medição formal.
- Precisão do ETA/alertas em operação real: o backtest usa viagens **sintéticas** e não atinge as metas propostas (`BACKTEST.md`).
