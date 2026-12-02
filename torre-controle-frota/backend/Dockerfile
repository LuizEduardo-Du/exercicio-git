FROM python:3.12-slim
WORKDIR /srv
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app app
COPY backend/migrations migrations
COPY frontend frontend
COPY data/backtest data/backtest
ENV TORRE_RAIZ=/srv
CMD ["python", "-m", "uvicorn", "app.api.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
