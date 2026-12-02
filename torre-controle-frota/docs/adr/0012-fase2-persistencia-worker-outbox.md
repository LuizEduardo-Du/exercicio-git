# ADR 0012 — Fase 2: persistência em PostgreSQL, worker único, outbox/SSE

Status: aceito

**Persistência.** O domínio (Fase 1) continua sem framework. Cada unidade de trabalho carrega o estado do PostgreSQL
(`Persistencia.montar`), deixa o domínio decidir e grava só o que mudou (`persistir`), tudo numa transação com
`pg_advisory_xact_lock` (um escritor por vez: worker + ações humanas). Janela carregada: viagens ativas + 30 dias de
histórico; conflitos/alertas abertos + 7 dias de resolvidos.

**Worker.** Processo próprio; líder por `pg_try_advisory_lock` em conexão dedicada (a trava cai com a conexão).
Heartbeat em `worker_heartbeat` (início commitado, fim atualizado). `/health` e o painel consideram o motor parado após
3 ciclos sem heartbeat (RF-28). Manutenção horária: partições de posição, descarte técnico, verificação da auditoria.

**Outbox/SSE.** Mudanças relevantes gravam `outbox_evento` na mesma transação; um trigger faz `NOTIFY torre_eventos`.
A API faz `LISTEN`, e cada stream lê a outbox a partir do `Last-Event-ID` (o id do evento é o id da outbox). O banco é a
fonte da verdade: se o LISTEN cair, o stream ainda consulta a cada 15 s. Campos que mudam todo ciclo
(`ultima_avaliacao_em`, mensagem, % do SLA) NÃO geram evento.

**Segurança.** Argon2id; sessão no banco (token só no cookie, hash no banco); cookie HttpOnly + SameSite=Strict;
CSRF por token de sessão em todo método de escrita; bloqueio após 5 falhas (15 min); papéis
VISUALIZADOR < PLANTONISTA < SUPERVISOR < GESTOR < ADMIN; conta DISPOSITIVO é sempre somente leitura e restrita a
`redes_permitidas`. Auditoria encadeada por hash (trigger + `auditoria_verifica()`); o papel da aplicação não tem
UPDATE/DELETE em `auditoria` nem em `evento_viagem`.

**Desvios do prompt v2:** migrações por runner SQL próprio (não Alembic); SQLAlchemy não usado (psycopg direto);
`mypy --strict` aplicado só ao domínio; HTTPS/Caddy e Docker Compose escritos mas NÃO testados (sem Docker aqui).
