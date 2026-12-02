#!/usr/bin/env python
"""Backtest do motor de alertas/ETA. Uso: python tools/backtest.py [--gerar] [--passo 30] -> docs/BACKTEST.md"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "backend"))

from app.backtest import dataset  # noqa: E402
from app.backtest.engine import METAS, rodar_backtest  # noqa: E402


def markdown(m: dict) -> str:
    ap, ant, e = m["atraso_provavel"], m["antecedencia_h"], m["erro_eta_p50_h"]
    ok = lambda b: "✔" if b else "✘"  # noqa: E731
    aviso = ("> **Dados SINTÉTICOS.** Este relatório valida a máquina de backtest. Os números NÃO calibram a operação real: "
             "isso exige viagens históricas reais anonimizadas (entregável da Fase 0).\n\n") if m["sintetico"] else ""
    return f"""# Backtest do motor (RF-25)

{aviso}Passo de simulação: {m['passo_min']} min · viagens: {m['viagens']} · atrasadas (fora do prazo contratual): {m['atrasadas']}

| Métrica | Resultado | Meta **proposta** | Atende |
|---|---|---|---|
| Cobertura do `ATRASO_PROVAVEL` (atrasadas que foram avisadas) | {ap['cobertura']} | ≥ {METAS['cobertura_atraso_provavel_min']} | {ok(m['metas']['cobertura'])} |
| Precisão do `ATRASO_PROVAVEL` (avisos que de fato atrasaram) | {ap['precisao']} | ≥ {METAS['precisao_atraso_provavel_min']} | {ok(m['metas']['precisao'])} |
| Antecedência do 1º aviso, mediana (h antes do prazo) | {ant['mediana']} (p25 {ant['p25']}, mín. {ant['minima']}) | ≥ {METAS['antecedencia_mediana_h_min']} h | {ok(m['metas']['antecedencia'])} |
| Alertas ATENÇÃO/CRÍTICO por viagem | {m['alertas_por_viagem']} | ≤ {METAS['alertas_por_viagem_max']} | {ok(m['metas']['ruido'])} |
| Erro do ETA P50 a 50% da viagem (MAE, h) | {e['0.5']['mae']} | ≤ {METAS['mae_eta_50pct_h_max']} h | {ok(m['metas']['mae_50pct'])} |

Erro do ETA P50 (MAE / viés em horas; viés > 0 = o ETA prevê chegada mais tarde que a real):

| Ponto da viagem | MAE | Viés |
|---|---|---|
| 25% | {e['0.25']['mae']} | {e['0.25']['vies']} |
| 50% | {e['0.5']['mae']} | {e['0.5']['vies']} |
| 75% | {e['0.75']['mae']} | {e['0.75']['vies']} |

**Gate da Fase 4 (backtest): {'APROVADO nas metas propostas' if all(m['metas'].values()) else 'NÃO APROVADO'}.**

Como ler: com só {m['atrasadas']} viagens atrasadas em {m['viagens']}, cobertura e antecedência são estatisticamente frágeis; a precisão baixa
mostra que `ATRASO_PROVAVEL` (ETA P50 > prazo) dispara em muitas viagens que depois recuperam o tempo. Antes de ligar escalonamento
em produção, calibre com viagens reais: candidatos são exigir o P80, exigir persistência por N ciclos, ou aplicar margem sobre o prazo.
Os alertas de parada fora de ponto autorizado e de direção contínua pesam no ruído: o conjunto sintético tem motoristas que
param fora de postos em 30% dos casos.

As metas acima são **propostas minhas** — o gate da Fase 4 exige que sejam definidas com você. O resultado é determinístico
(mesma entrada, mesma saída). Reproduzir: `python tools/backtest.py --passo {m['passo_min']}`.
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gerar", action="store_true", help="(re)gera o conjunto SINTÉTICO em data/backtest/")
    ap.add_argument("--passo", type=int, default=30)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.gerar or not dataset.CAMINHO_PADRAO.exists():
        print("gerado:", dataset.salvar(dataset.gerar()))
    m = rodar_backtest(dataset.carregar(), a.passo)
    if a.json:
        print(json.dumps({k: v for k, v in m.items() if k != "por_viagem"}, indent=2))
    (RAIZ / "docs" / "BACKTEST.md").write_text(markdown(m), encoding="utf-8")
    print("docs/BACKTEST.md atualizado")


if __name__ == "__main__":
    main()
