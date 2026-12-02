# Guia de instalação — Torre de Controle da Frota

Para quem vai colocar o sistema para rodar no servidor local. Leia primeiro a seção 1 (o que você está instalando) — ela evita
surpresas. Tempo estimado com Docker: 20–30 minutos.

## 1. O que você está instalando (leia antes)

Esta é uma versão de **DEMONSTRAÇÃO / HOMOLOGAÇÃO**. Ela funciona de ponta a ponta, mas com **dados fictícios**:

- O TTL e o rastreador são **simulados** (9 veículos de mentira na rota Candeias → Luís Eduardo Magalhães). Os adapters reais ainda não
  existem: dependem de informações da empresa (`PENDENCIAS.md`, itens bloqueantes 1–3).
- Os usuários vêm com **senhas de demonstração conhecidas** (seção 6). Troque-as antes de deixar qualquer pessoa acessar.
- Os parâmetros legais (jornada, descanso, direção) **não foram validados** pelo jurídico/RH. O painel mostra uma faixa amarela avisando.
- **Não use para decidir nada sobre motoristas reais**, nem como prova legal de jornada.

O que você pode fazer hoje: subir, ver funcionando, mostrar para a equipe, testar com plantonistas, avaliar a infraestrutura e preparar
o servidor para quando os adapters reais chegarem.

> **Integração com o painel geral (Central de Controle):** leia `docs/INTEGRACAO_CENTRAL_DE_CONTROLE.md` §0. Para a rede interna sem DNS, use `docker compose -f docker-compose.yml -f docker-compose.lan.yml up -d`
> (Torre em `http://<IP>:8792`) e o atalho `deploy/windows/Abrir_Torre_de_Viagens.bat` (não testado no Windows).

## 2. Requisitos do servidor

| Item | Mínimo para a demonstração | Observação |
|---|---|---|
| Sistema | Linux 64 bits (testado: Ubuntu 24.04) | Windows Server **não foi testado** (veja §12) |
| CPU / RAM / disco | 2 vCPU, 4 GB, 20 GB | Dimensionamento de produção (300 veículos, 6 meses de posições) **não foi medido** |
| Rede | Porta 443 (Docker) ou 8000 (sem Docker) liberada para a rede interna | O banco **não** é exposto fora do servidor |
| Relógio | NTP ativo | Todos os horários são gravados em UTC e exibidos em America/Bahia |
| Internet | Só para instalar (baixar imagens/pacotes) | Depois o sistema roda sem internet, inclusive o mapa |

## 3. O que vem no pacote

```
torre-controle-frota/
├── backend/      código da API e do worker (Python), migrações do banco, testes
├── frontend/     painel (HTML/JS), com o mapa MapLibre empacotado (funciona offline)
├── deploy/       docker-compose.yml, Caddyfile (HTTPS), scripts de instalação, backup, restauração e watchdog
├── tools/        banco de desenvolvimento, backtest, roteiro do mapa offline
├── data/         conjunto sintético do backtest; tiles/ (mapa-base, vazio)
└── docs/         esta documentação
```

## 4. Instalação com Docker (recomendada) — testada

Requisitos: Docker Engine 24+ com o plugin Docker Compose v2 (`docker compose version`).

```bash
# 1) copie a pasta torre-controle-frota para o servidor (ou git clone) e entre em deploy/
cd torre-controle-frota/deploy

# 2) crie o arquivo de configuração
cp .env.exemplo .env
nano .env          # troque as DUAS senhas e defina TORRE_HOST (nome pelo qual o painel será acessado, ex.: torre.suaempresa.local)

# 3) suba tudo (a primeira vez baixa imagens e constrói: alguns minutos)
docker compose up -d --build

# 4) confira (todos devem ficar "Up"/"healthy"; o serviço "migrar" termina com "Exited (0)" — isso é normal)
docker compose ps
curl -sk https://localhost/api/v1/health      # deve mostrar "status":"ok" e "motor_ok":true em até ~1 minuto
```

Abra `https://<TORRE_HOST>/` no navegador. O certificado é de uma autoridade **interna** do Caddy: o navegador vai avisar até você
instalar essa autoridade (seção 7).

O que sobe: `db` (PostgreSQL 16 + PostGIS), `migrar` (cria as tabelas e os dados fictícios, depois sai), `api`, `worker` (calcula a cada 60 s),
`proxy` (Caddy, HTTPS). Os dados ficam no volume `pgdata` e **sobrevivem** a `docker compose down`; só `down -v` apaga tudo.

Parar / iniciar: `docker compose stop` / `docker compose start`. Logs: `docker compose logs -f worker api`.

## 5. Instalação sem Docker (alternativa)

Pré-requisitos (como root): `apt-get install -y python3 python3-venv postgresql postgresql-16-postgis-3 curl` (ajuste o 16 à sua versão).

```bash
cd torre-controle-frota
sudo ./deploy/instalar_sem_docker.sh
```

O script: copia o código para `/opt/torre`, cria o ambiente Python, gera `/opt/torre/torre.env` (senha do banco aleatória, permissão 600),
cria o banco e o papel `torre_app`, aplica as migrações, semeia os dados fictícios e cria os serviços `torre-api` e `torre-worker`
(systemd). Pode ser executado de novo para atualizar (não recria senhas nem apaga dados). Variáveis úteis: `DEST`, `DB_NAME`, `DB_HOST`,
`DB_PORT`, `PSQL_ADMIN`, `COM_SYSTEMD=0`, `SERVIR_PORTA`.

Foi **testado** o script, a migração, a semeadura e a subida de API e worker. **Não foi testada** a criação dos serviços systemd
(`COM_SYSTEMD=1`) — se algo falhar ali, rode API e worker manualmente (veja `docs/RUNBOOK.md`) e avise.
Nesse modo a API fala HTTP na porta 8000; para HTTPS ponha o Caddy ou o nginx na frente (seção 7) e ajuste `TORRE_COOKIE_SEGURO=true` e
`TORRE_CONFIAR_PROXY=true` em `/opt/torre/torre.env`.

## 6. Segurança logo após instalar (obrigatório)

Usuários de demonstração (senhas **públicas**, estão neste repositório):

| Login | Perfil | Senha de demonstração |
|---|---|---|
| visualizador | só leitura | `visu123` |
| plantonista | opera (ACK, baixa, classificar parada, emergência) | `plantao123` |
| supervisor | + cancelar viagem | `super123` |
| gestor | + parâmetros legais, auditoria, backtest | `gestor123` |
| admin | + usuários | `admin123` |
| tv | dispositivo da sala (somente leitura, só da rede `127.0.0.0/8`) | `tv-sala-123` |

Crie o seu administrador, troque as senhas e desative o que não for usar (comandos para Docker; sem Docker use
`/opt/torre/venv/bin/python -m app.infra.usuarios_cli ...` dentro de `/opt/torre/backend`):

```bash
cd torre-controle-frota/deploy
docker compose exec api python -m app.infra.usuarios_cli criar-admin  --login seu.nome --nome "Seu Nome"   # pede a senha (mín. 10 caracteres)
docker compose exec api python -m app.infra.usuarios_cli trocar-senha --login admin
docker compose exec api python -m app.infra.usuarios_cli trocar-senha --login plantonista
docker compose exec api python -m app.infra.usuarios_cli desativar    --login visualizador
docker compose exec api python -m app.infra.usuarios_cli listar
```

Outras regras: nunca exponha o painel à internet; mantenha o banco sem porta publicada (já é assim no `docker-compose.yml`); proteja o arquivo
`.env` (`chmod 600`); a conta `tv` só funciona de IPs cadastrados — para a TV da sala, peça ao perfil ADMIN criar um usuário do tipo
`DISPOSITIVO` com a rede da sala (`POST /api/v1/admin/usuarios` com `"tipo":"DISPOSITIVO","redes_permitidas":["192.168.10.0/24"]`) e abra
`https://<TORRE_HOST>/?tv=1` nela.

Perfis, auditoria e LGPD: `docs/SEGURANCA_E_LGPD.md`.

## 7. HTTPS e acesso pela rede

O `Caddyfile` usa certificado interno (`tls internal`). Para os navegadores confiarem:

```bash
cd torre-controle-frota/deploy
docker compose cp proxy:/data/caddy/pki/authorities/local/root.crt ./torre-ca.crt
```

Distribua `torre-ca.crt` e importe nas "Autoridades de certificação raiz confiáveis" dos computadores que vão abrir o painel (ou use a política
de grupo/MDM da empresa). `TORRE_HOST` precisa ser um nome que resolva na sua rede (DNS interno ou arquivo `hosts`). **Foi testado apenas
com `localhost`**; se acessar por IP ou nome interno e o certificado der erro, o ajuste é no `Caddyfile`.
Se a empresa já tem certificado próprio, troque `tls internal` por `tls /caminho/cert.pem /caminho/chave.pem`.

## 8. Backup e restauração

```bash
cd torre-controle-frota/deploy
./backup_docker.sh                 # cria backups/torre_AAAAMMDD_HHMMSS.dump (+ checksum); mantém 14 dias
./backup_docker.sh --testar        # restaura o mais recente num banco descartável e confere contagens e a cadeia de auditoria
```

Agende no cron (`crontab -e`): `15 2 * * *  cd /caminho/torre-controle-frota/deploy && ./backup_docker.sh >> backups/backup.log 2>&1`.
Teste a restauração **todo mês** e anote a data. Guarde também uma cópia dos backups **fora** do servidor.
Sem Docker: `deploy/backup.sh` e `deploy/restore_test.sh` (usam as variáveis padrão do PostgreSQL: `PGHOST`, `PGUSER`, `PGDATABASE`).

Restauração de verdade (desastre): `docker compose stop api worker` → recriar o banco → `docker compose exec -T db pg_restore -U postgres --no-owner -d torre < backups/ARQUIVO.dump`
→ `docker compose up -d`. O teste mensal acima cobre a parte mais arriscada (o dump é válido e a auditoria continua íntegra); o procedimento
completo de desastre **não foi ensaiado ponta a ponta**.

## 9. Monitoramento

- `https://<TORRE_HOST>/api/v1/health`: `status` (`ok` / `degradado`), `motor_ok`, idade do último dado de cada fonte.
- O painel mostra uma **faixa vermelha** se o worker parar por mais de 3 ciclos.
- `deploy/watchdog.sh`: roda **fora** dos contêineres (cron a cada 2 min) e avisa se a torre ou o motor pararam. Defina `AVISO_CMD` com o comando que
  envia e-mail/Teams; sem ele só escreve no log.
- Os healthchecks do Docker reiniciam automaticamente o que cair (`restart: unless-stopped`).

## 10. Atualizar para uma versão nova

```bash
cd torre-controle-frota            # com o código novo no lugar
git pull                           # ou copie os arquivos novos
cd deploy && ./backup_docker.sh    # SEMPRE faça backup antes
docker compose up -d --build       # o serviço "migrar" aplica as migrações novas sozinho
```
Para voltar atrás: restaure o backup e suba a versão anterior do código.

## 11. Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Navegador avisa "conexão não é particular" | Autoridade interna do Caddy não instalada | Seção 7 |
| Faixa vermelha "MOTOR PARADO" | Worker caiu ou não iniciou | `docker compose logs worker`; `docker compose restart worker` |
| `docker compose ps` mostra `migrar` "Exited (0)" | Normal (ele só prepara o banco e sai) | Nada |
| `migrar` falha | Senha do `.env` diferente da usada ao criar o volume | `docker compose down -v` (apaga os dados de demonstração) e suba de novo |
| Painel carrega mas sem viagens | Worker ainda no primeiro ciclo | Aguarde 1 minuto |
| "credenciais inválidas" com a senha certa | Conta bloqueada por 5 erros (15 min) | Aguarde ou use `usuarios_cli trocar-senha` |
| TV da sala não entra ("fora das redes permitidas") | O IP da TV não está no cadastro do dispositivo | §6 |
| `TORRE_FONTES ... não é suportado` | Alguém definiu fonte real | Só existe a fonte demo até a Fase 0 |

Reiniciar a demonstração do zero (apaga tudo): `docker compose down -v && docker compose up -d --build`. Os horários dos dados fictícios são
relativos ao **primeiro start**; com o passar dos dias as viagens "envelhecem" — recomece a demonstração antes de apresentá-la.

## 12. O que NÃO foi testado

- Windows Server (a pergunta "qual é o sistema operacional do servidor?" ainda está aberta em `PENDENCIAS.md`). Docker Desktop/WSL2 deve funcionar, sem garantia.
- Criação dos serviços systemd pelo script da §5.
- HTTPS por IP ou por nome interno (só `localhost`).
- Carga de produção: 300 veículos / 6 meses de posições (medi só ~10 veículos).
- Restauração de desastre completa e reinício do banco com a API em carga.
