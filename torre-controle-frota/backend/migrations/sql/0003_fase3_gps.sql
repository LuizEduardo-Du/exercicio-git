-- Fase 3 — GPS e paradas
ALTER TABLE viagem ADD COLUMN chegada_destino_geocerca_em timestamptz;   -- entrada na geocerca do último destino (qualidade da baixa)
ALTER TABLE viagem_calculo ADD COLUMN gps_estado jsonb NOT NULL DEFAULT '{}';  -- âncora de reprocessamento, última posição, etc.
CREATE INDEX ix_parada_viagem ON parada (viagem_id, inicio_em);
CREATE INDEX ix_posicao_recebido ON posicao (veiculo_id, recebido_em);   -- reprocessar quando chega posição antiga
