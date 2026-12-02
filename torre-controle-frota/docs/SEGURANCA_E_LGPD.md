# Segurança e LGPD — o que existe e o que falta

## Implementado e testado
| Controle | Como |
|---|---|
| Autenticação | Login com Argon2id; bloqueio de 15 min após 5 erros; sessão de 12 h (dispositivo: 30 dias) guardada no banco; só o hash do token fica no banco |
| Autorização | 5 perfis (VISUALIZADOR < PLANTONISTA < SUPERVISOR < GESTOR < ADMIN); conta `DISPOSITIVO` é sempre somente leitura e restrita por rede |
| Cookies / CSRF | `HttpOnly`, `SameSite=Strict`, `Secure` atrás de HTTPS; toda escrita exige o token CSRF da sessão |
| Auditoria | Toda ação humana relevante vai para `auditoria` encadeada por hash; o papel da aplicação não consegue alterar nem apagar; `GET /api/v1/admin/auditoria/verificar` (GESTOR+) detecta adulteração; o worker verifica de hora em hora |
| Banco | Papel da aplicação sem superusuário; PostgreSQL não exposto fora do servidor |
| Segredos | Senhas em `.env` / `torre.env` (modo 600), nunca no código; CPF (quando existir) como HMAC com chave fora do banco |
| Dados somente leitura nas fontes | O sistema nunca escreve no TTL, rastreador ou planilha |
| Não repúdio de parâmetros | Parâmetros legais exigem `validado_por`; alteração abre nova vigência e volta a exigir validação |

## Ainda NÃO feito
- Checklist OWASP ASVS nível 1 (não foi executado) e teste de intrusão.
- RIPD (relatório de impacto), base legal por finalidade e política de retenção formalizadas com o jurídico (as posições têm retenção técnica de 180 dias por descarte de partição).
- Fluxo de **contestação** pelo motorista (LGPD art. 20) — Fase 5.
- Cadastro de CPF/telefone de motoristas (o modelo existe; nada é coletado hoje).
- Troca obrigatória de senha no primeiro acesso, MFA, expiração de senha.
- Rate limit na API além do bloqueio de login.

## Dados pessoais hoje
Nome do motorista, placa e posição do veículo. Na demonstração são **fictícios**. Antes de usar dados reais: definir base legal, retenção e quem acessa o quê.
