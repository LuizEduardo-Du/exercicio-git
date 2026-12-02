"""Configuração de INFRAESTRUTURA (.env). Regras de negócio ficam na tabela `parametro`."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TORRE_", env_file=".env", extra="ignore")

    db_dsn: str = "postgresql://torre_app:torre_app@localhost:5433/torre"
    db_dsn_admin: str = "postgresql://postgres@localhost:5433/torre"  # só migrações/manutenção
    ciclo_s: float = 60
    cookie_seguro: bool = False        # True atrás de HTTPS (Caddy)
    confiar_proxy: bool = False        # lê X-Forwarded-For do Caddy
    sessao_horas: int = 12
    sessao_dispositivo_dias: int = 30
    retencao_posicoes_dias: int = 180
    fontes: str = "demo"              # só 'demo' existe: os adapters reais (TTL, rastreador) dependem da Fase 0


def settings() -> Settings:
    return Settings()
