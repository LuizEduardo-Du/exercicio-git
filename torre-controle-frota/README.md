# Torre de Controle da Frota

Veja `RESUMO.md` e `docs/PROMPT_V2_ANALISE_COMPLETA.md`.

## Fase 1 — Torre Mínima (DADOS FICTÍCIOS)
TTL simulado → abertura automática de viagem → conflitos → prazo contratual, ETA sem GPS e situação do prazo
→ 4 alertas → painel com polling de 30 s e modo TV.

```bash
cd backend && pip install -r requirements.txt
python -m pytest -q                                   # 30 testes
TORRE_CICLO_S=10 python -m uvicorn app.api.main:app_factory --factory --port 8000
# http://localhost:8000   (TV: /?tv=1)
```
Usuários fictícios: `plantonista/plantao123`, `supervisor/super123`, `tv/tv-sala-123` (somente leitura).
Ou: `docker compose -f deploy/docker-compose.yml up --build`.

**Limites desta fase:** estado em memória, sem GPS, sem SSE, sem RBAC completo (Fase 2); adapter TTL real
depende da Fase 0 (ver `docs/PENDENCIAS.md`).
