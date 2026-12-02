# Manual do plantonista (1 página)

> Versão de demonstração: os veículos e alertas que você vê são **fictícios**.

## Entrar
Abra o endereço do painel, informe usuário e senha. A sessão dura 12 horas. **Abra o plantão** no botão do topo ("Abrir plantão") ao assumir e
**feche** ao sair — sem plantão aberto, alertas críticos sobem direto para o supervisor.

## Ler a tela
- **Faixas no topo**: vermelha "MOTOR PARADO" (os dados podem estar velhos — avise o supervisor); amarela "parâmetro legal não validado" (os cálculos de
  jornada ainda não têm aval do jurídico); **vermelha forte 🚨 EMERGÊNCIA** (veja abaixo).
- **Cartões**: viagens ativas, no prazo, em risco, atrasadas, conflitos abertos, alertas críticos.
- **Tabela de viagens** (as mais consumidas do SLA primeiro): cor + texto da situação do prazo (✔ no prazo, ⚠ em risco, ✖ atrasada), movimento
  (em movimento, parado, sem sinal), % do SLA consumido, prazo, ETA P50/P80 (e se veio de "simulação de jornada" ou "por tempo"). A etiqueta
  **degrau 11 h** avisa que a viagem vai precisar de mais um descanso de 11 h além do previsto.
- **Incidentes** (à direita): 1 por viagem, com todos os alertas dela dentro. Trabalhe o incidente, não cada alerta.
- **Fila de conflitos**: CT-es que não viraram viagem (sem veículo, sem rota, veículo com viagem aberta, cancelamento com viagem em movimento).

## Tratar um incidente (3 cliques)
1. **Reconhecer incidente** — registra que você assumiu (reconhece todos os alertas dele). Alerta crítico sem reconhecimento **sobe** para supervisor e depois gestor.
2. Faça o contato/ação necessária (ligar para o motorista etc.).
3. **Resolver** e escreva o que foi feito. Se a condição continuar verdadeira, o alerta reabre.

## Conflitos
- *CT-e sem veículo*: **Informar placa** (com o motivo/fonte). *Veículo com viagem aberta*: **Fechar anterior e abrir** se a anterior já descarregou.
- *Cancelamento com movimento*: o sistema **nunca** cancela sozinho um caminhão que já andou. Supervisor decide: cancelar viagem ou manter.
- Todo conflito pode ser descartado **com motivo**.

## Detalhe da viagem (clique na linha)
Mapa local com a trilha, **onde o tempo foi gasto** (pátio de origem, direção, descansos previstos, extraordinário justificado, não justificado, pendente,
fila no destino, descarga), conformidade (MOPP/certificados: vencido, a vencer, **sem dado** — nunca "OK" sem dado), relógio de jornada e paradas.
- **Classificar parada pendente**: escolha o motivo na lista. Parada justificada como extraordinária (fiscalização, pane, clima…) **empurra o prazo
  ajustado**; descanso legal **nunca** é tratado como falha do motorista. A espera na origem aparece medida, mas não é cobrada de ninguém.

## Baixa (fim da viagem)
Botão **Dar baixa** quando a descarga terminar (motivo obrigatório). Dê a baixa **na hora**: baixa tardia aumenta artificialmente o tempo de viagem e aparece
no indicador "qualidade da baixa".

## Emergência 🚨
Surge sozinha quando o rastreador manda o botão de pânico, ou você registra no detalhe da viagem (**Registrar emergência**). A faixa mostra cronômetro,
ONU/classe de risco, produto e telefones de emergência; liga o som contínuo se você clicou em "🔔 som" (clique uma vez no começo do plantão). Ela vai direto
ao nível mais alto. **Reconhecer** para o som; resolver exige motivo.

## Regras que valem sempre
O sistema nunca sugere encurtar descanso. O relógio de jornada é um **indicador operacional**, não prova legal (a prova é o tacógrafo). Nenhuma sanção deve
se basear só no dado do sistema (LGPD art. 20: o motorista pode pedir revisão).
