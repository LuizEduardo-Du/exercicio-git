#!/usr/bin/env bash
# CI local: lint, tipos no domínio, testes com cobertura. Requer o banco de teste (tools/dev_db.sh start).
set -euo pipefail
cd "$(dirname "$0")/../backend"
ruff check app tests
mypy --strict app/domain
python -m pytest -q --cov=app/domain --cov-report=term-missing --cov-fail-under=80
