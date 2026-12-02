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
