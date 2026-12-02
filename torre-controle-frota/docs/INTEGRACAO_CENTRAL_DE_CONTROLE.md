# Integração com a Central de Controle (sistema hospedeiro)

A Torre de Viagens será **uma opção dentro da Central de Controle** que a empresa já usa. Este documento diz como ela se encaixa, o que já está pronto
e o que o supervisor precisa decidir/confirmar. Baseado numa foto da tela do sistema atual (sem dados pessoais copiados para cá).

## 0. Atualização — o que o atalho "Abrir Painel Torre de Controle" revelou

O arquivo recebido (`Abrir_Painel_Torre_de_Controle.exe`) **não é um executável**: é um script de lote do Windows com PowerShell embutido (4 KB). Foi lido, **não executado**.
Ele não envia dados para fora; só procura o painel na rede e abre o navegador. Fatos que ele mostra sobre o sistema atual:

| Fato no script | Consequência |
|---|---|
| O painel roda num **notebook** (nome de máquina citado como último recurso), não num servidor | O sistema hospedeiro depende de um notebook ligado e na rede (o próprio script avisa: "pode estar desligado, fora da empresa ou com o Wi-Fi caído") |
| Porta **8791**, página `/geral`, assinatura em `/torre-ping` (`{"torre":"transbahia"}`) | É uma aplicação própria e leve, em HTTP; para a Torre seguir o mesmo padrão ela ganhou `/torre-ping` e a porta 8792 |
| O atalho varre as faixas `10.2.x.x` à procura da porta, porque não há DNS nem IP fixo | A Torre usa o mesmo método (`deploy/windows/Abrir_Torre_de_Viagens.bat`) |
| Modo `tv` abre o Chrome em tela cheia (quiosque) | Idem na Torre (`... tv` abre `?tv=1`; a TV precisa entrar uma vez com a conta de dispositivo; a sessão dura 30 dias) |
| Usa `-ExecutionPolicy Bypass` e `iex` do próprio arquivo | Comum nesse tipo de atalho, mas pode ser bloqueado por antivírus/política da TI; vale a TI conhecer |

**Isso muda o plano de instalação.** A Torre precisa de PostgreSQL + PostGIS e de um worker ligado 24 horas, com backup: **não deve rodar num notebook** nem no mesmo
processo do painel geral. A recomendação é rodá-la no **servidor local do supervisor (Linux + Docker, que é o caminho testado)** e integrá-la ao painel geral de uma destas formas:

| Opção | Como | Login | Esforço no painel geral | Estado |
|---|---|---|---|---|
| **A. Link para a Torre (recomendada para começar)** | O menu "Torre de Viagens" do painel geral abre `http://<IP-do-servidor>:8792/` (nova aba). Comando: `docker compose -f docker-compose.yml -f docker-compose.lan.yml up -d` | Login próprio da Torre (usuários do `usuarios_cli`) | Só adicionar um link/atalho | Pronta; atalho `.bat` **não testado no Windows** |
| B. Dentro do painel geral por proxy (`/torre/`) | O painel geral encaminha `/torre/*` ao servidor da Torre com os cabeçalhos `X-Remote-*` (seções 2–3) | Único (herdado) | O painel geral precisa saber fazer proxy e repassar usuário/perfil | Pronta na Torre; depende do painel geral |
| C. Tudo no notebook (Windows) | Rodar a Torre onde está o painel | — | — | **Não recomendada** (sem Docker/Windows testados; notebook não é servidor) |

Comece pela **A**; migre para a **B** se o painel geral puder encaminhar `/torre/` (aí o plantonista usa um só login). Em qualquer opção, o painel geral continua sendo o dono do cadastro e da identidade; a Torre guarda o seu próprio banco.

## 1. O que a tela do sistema atual mostra (e o que isso implica)

| Observação na tela | Implicação para a Torre |
|---|---|
| Menu lateral verde, seções **OPERAÇÃO**, QSMA, CUSTOS E CONTRATOS, PESSOAS E DOCUMENTOS | A Torre entra como item novo em **OPERAÇÃO**, perto de "Acompanhamento CT-e e MDF-e" |
| Cabeçalho com trilha "Central de Controle / página", usuário + **perfil (ex.: Plantonista)**, "Trocar senha", "Sair", "Ocultar menu", "Tema" | Login e perfil já existem no hospedeiro: a Torre usa **login único** (SSO por cabeçalho) e não pede senha de novo; ela herda o tema claro/escuro |
| Endereço por IP da rede interna, sem HTTPS ("Não seguro"), módulo em `/cte/` | A Torre sobe em `/torre/` no **mesmo endereço**; sem HTTPS o cookie de sessão trafega sem criptografia na rede interna (veja §6) |
| Tema escuro, fundo grafite, verde institucional, acento laranja, números em fonte monoespaçada | O painel foi reestilizado nessa linha (cores e cartões); trocar o verde/laranja exato é mudar 2 variáveis CSS |
| **Acompanhamento CT-e e MDF-e → Lançar carga / Fila de pendências / Histórico** com *programador, viagem·lote, placas, motorista, rota, volume, frete, centro de custo* | O sistema **já tem o vínculo carga → placas → motorista → rota**: provavelmente a resposta à pendência bloqueante nº 1 (como ligar CT-e à placa). Falta confirmar de onde vem o CT-e autorizado |
| **Frota**, **Rotas e centros de custo** | Fontes naturais do cadastro de veículos, motoristas e rotas (hoje a Torre usa dados fictícios) |
| **Auditoria de Jornada** e **Violações de Condutores** (QSMA) | **Sobreposição** com o relógio de jornada e os alertas de direção da Torre — decidir qual é a fonte da verdade (§5) |

Nome sugerido do item: **"Torre de Viagens"** (o hospedeiro já chama a sua área de "Torre de Controle", então evita-se o mesmo nome).

## 2. Como o encaixe funciona

```
 navegador ──► Central de Controle (IP/porta atual)
                 ├─ /cte/ ... ............... módulos atuais
                 └─ /torre/ ──(proxy)──► Torre (API + painel)   ← recebe X-Remote-User / X-Remote-Nome / X-Remote-Perfil
```
1. O item de menu "Torre de Viagens" aponta para `/torre/`. O conteúdo pode abrir na página inteira ou dentro do layout do hospedeiro num `<iframe src="/torre/?embed=1">`
   (mesma origem, então cookies e SSE funcionam). `?embed=1` esconde o cabeçalho da Torre (o do hospedeiro já existe). Exemplo visual: `docs/integracao/exemplo_hospedeiro.html`.
2. O **proxy do hospedeiro** autentica a pessoa como já faz hoje e encaminha `/torre/*` para a Torre acrescentando os cabeçalhos `X-Remote-User`, `X-Remote-Nome`, `X-Remote-Perfil`.
   A Torre cria/atualiza o usuário `sso:<login>` e abre a sessão sozinha. **Os cabeçalhos só são aceitos de IPs listados em `TORRE_SSO_PROXIES`** e a Torre nunca deve ficar acessível diretamente pela rede.
3. **Perfis** (cabeçalho `X-Remote-Perfil` → perfil da Torre): visualizador/consulta → VISUALIZADOR; **plantonista → PLANTONISTA**; supervisor → SUPERVISOR; gestor/coordenador → GESTOR;
   administrador/admin → ADMIN. Qualquer outro valor ou ausência → **VISUALIZADOR** (menor privilégio). Ajuste o mapa em `backend/app/api/seguranca.py` (`PERFIL_HOSPEDEIRO`) se os nomes de perfil do hospedeiro forem outros.
4. **Tema**: `?tema=claro` na URL, ou o hospedeiro envia `iframe.contentWindow.postMessage({tipo:'tema', valor:'claro'|'escuro'}, '*')` ao clicar em "Tema".
5. Subitens possíveis: "Painel de viagens" (`/torre/`) e "Modo TV (sala)" (`/torre/?tv=1`; a TV usa conta de dispositivo local, não SSO).

## 3. Configuração da Torre (modo integrado)

Variáveis (`.env` da Torre; todas começam com `TORRE_`):

| Variável | Valor | Para quê |
|---|---|---|
| `TORRE_AUTH_MODO` | `cabecalho` | Login único pelo hospedeiro (`local` = login próprio, como na demonstração) |
| `TORRE_BASE_PATH` | `/torre` | Prefixo sob o qual o proxy a serve |
| `TORRE_SSO_PROXIES` | IP(s) de onde o proxy chega à API, separados por vírgula | Quem pode afirmar a identidade do usuário |
| `TORRE_COOKIE_SEGURO` | `false` enquanto o hospedeiro for HTTP; `true` se for HTTPS | Atributo `Secure` do cookie |

**Docker**: `docker compose -f docker-compose.yml -f docker-compose.integrado.yml up -d --build` (em `deploy/`, com `TORRE_SSO_PROXIES` no `.env`). Esse modo não sobe o Caddy e publica a API só em `127.0.0.1:8000`.
Atenção: pela NAT do Docker a API enxerga o proxy local com o IP do *gateway* da rede (ex.: `172.18.0.1`), não `127.0.0.1`. Se o login único não funcionar, olhe o log da API
(`docker compose logs api | grep torre.sso`): a linha "origem X não está em TORRE_SSO_PROXIES" mostra o IP a cadastrar.
**Sem Docker**: use o instalador e acrescente as 3 variáveis em `/opt/torre/torre.env`; suba a API em `127.0.0.1`.

### Exemplos de proxy (adapte ao servidor web do hospedeiro)
nginx:
```nginx
location /torre/ {
    proxy_pass http://127.0.0.1:8000/;            # a barra final remove o prefixo /torre
    proxy_set_header X-Remote-User   $remote_user_do_hospedeiro;   # ← de onde o hospedeiro tira o login (sessão/auth_request)
    proxy_set_header X-Remote-Nome   $nome_do_hospedeiro;
    proxy_set_header X-Remote-Perfil $perfil_do_hospedeiro;
    proxy_buffering off;                           # obrigatório para o tempo real (SSE)
    proxy_read_timeout 1h;
}
```
Apache: `ProxyPass /torre/ http://127.0.0.1:8000/` + `RequestHeader set X-Remote-User ...` + `SetEnv proxy-sendchunked 1` e `flushpackets=on` no ProxyPass do SSE.
Se o próprio hospedeiro for uma aplicação (Node/Flask/PHP…) em vez de nginx/Apache, a regra é a mesma: encaminhar `/torre/*` sem o prefixo, com os 3 cabeçalhos, sem buferizar.

## 4. O que foi testado e o que não foi
- **Testado (automático, 10 testes)**: prefixo injetado no painel; cabeçalho aceito só de IP confiável; usuário e sessão criados; mapeamento de perfil com menor privilégio; cookie restrito a `/torre`;
  a conta SSO não entra por senha; modo local não aceita cabeçalho.
- **Testado (manual)**: painel dentro de uma maquete do hospedeiro (menu verde + cabeçalho) por um proxy simples que injeta os cabeçalhos: login único, tempo real (SSE) e visual funcionando em `/torre/`.
- **NÃO testado**: com o hospedeiro real; nginx/Apache (os trechos acima são ponto de partida); o overlay `docker-compose.integrado.yml` subindo contêineres (só a validação da sintaxe; o Docker deste ambiente não iniciou na hora);
  o comportamento dentro de `<iframe>` em navegadores corporativos com políticas restritivas (`X-Frame-Options`/CSP).

## 5. Dados: o que reaproveitar do hospedeiro (decisões do supervisor)
A Torre hoje lê fontes **fictícias**. O hospedeiro já guarda boa parte do que ela precisa; o caminho recomendado é um adapter **somente leitura** (banco ou API do hospedeiro):

| A Torre precisa de | Provável origem no hospedeiro | A confirmar |
|---|---|---|
| CT-e autorizado (gatilho) e MDF-e | "Acompanhamento CT-e e MDF-e" (viagem·lote, status) | Onde está a **data/hora de autorização** do CT-e? É o TTL ou o próprio hospedeiro? |
| Placas (cavalo + carreta) e motorista da viagem | "Lançar carga" / Fila de pendências | Tabela/API; como vira a chave CT-e ↔ viagem·lote |
| Rotas, clientes, centro de custo | "Rotas e centros de custo" | Tem origem/destino com coordenadas? SLA por rota? |
| Veículos, MOPP e certificados | "Frota", "Gestão de Pessoas", "Documentos" | Onde ficam as validades de MOPP/CIV/CIPP/CRLV |
| Posições do rastreador | (não aparece no menu) | Qual rastreador, como acessar |
| Jornada do motorista | **"Auditoria de Jornada"** | Se já calcula jornada a partir do tacógrafo/rastreador, a Torre **deve consumir** esse dado em vez de reestimar — evita dois números diferentes na tela |
| Violações (velocidade, direção) | **"Violações de Condutores" / "Painel Geral - Violações"** | Idem: reaproveitar em vez de duplicar alertas |

Regra de ouro: um dado, uma fonte. Onde o hospedeiro já tem o número oficial (jornada, violações), a Torre mostra e lê; onde a Torre calcula algo novo (onde o tempo foi gasto, ETA com degrau de 11 h, incidentes), ela é a fonte.

## 6. Segurança no ambiente atual (HTTP)
O hospedeiro roda em HTTP por IP. Com login único, a sessão da Torre herda esse risco: qualquer pessoa na mesma rede pode capturar o cookie. Recomendações, em ordem: (1) HTTPS no hospedeiro (a Torre muda só `TORRE_COOKIE_SEGURO=true`);
(2) a Torre nunca exposta direto: API em `127.0.0.1` ou rede interna do Docker; (3) `TORRE_SSO_PROXIES` com o menor conjunto de IPs possível; (4) revisar quem recebe o perfil Plantonista/Supervisor/Gestor no hospedeiro, porque ele passa a valer na Torre.

## 7. Perguntas para o supervisor (precisamos das respostas para fechar o encaixe)
1. Qual é a tecnologia do painel geral (a aplicação que responde em `:8791`: Python, Node, outra)? Ele consegue encaminhar `/torre/*` para outro servidor? Quem o mantém? Pode continuar num notebook?
2. Como o hospedeiro autentica hoje (sessão por cookie, JWT, tabela de usuários)? Dá para ele repassar `X-Remote-User/Nome/Perfil`? Quais são os **nomes exatos dos perfis**?
3. Qual banco de dados guarda CT-e/MDF-e, cargas, frota e rotas? Há API? Podemos criar um usuário **somente leitura**?
4. O CT-e autorizado entra por qual caminho (TTL → hospedeiro, ou o hospedeiro emite)?
5. "Auditoria de Jornada" e "Violações de Condutores" já usam dados de rastreador/tacógrafo? De qual fornecedor?
6. Há plano de HTTPS? O módulo pode abrir em `<iframe>` (sem `X-Frame-Options: DENY`)?
7. Aprovam o nome "Torre de Viagens" e o local do menu (OPERAÇÃO)?
