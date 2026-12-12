FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Непривилегированный пользователь: процесс не должен работать от root.
RUN useradd --create-home --uid 1000 appuser

# P2-18: кириллица в КП/PDF — без шрифтов DejaVu ReportLab уходит в Helvetica.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Allowlist вместо `COPY . .`: клиентские проекты, КП, выгрузки и документы
# не должны попадать в слои образа даже если .dockerignore забыли обновить.
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser alembic ./alembic
COPY --chown=appuser:appuser alembic.ini ./
COPY --chown=appuser:appuser prompts ./prompts
COPY --chown=appuser:appuser templates ./templates
COPY --chown=appuser:appuser assets ./assets
RUN mkdir -p /app/data /app/temp /app/output \
    && chown -R appuser:appuser /app/data /app/temp /app/output

USER appuser

# Smoke-check образа: у бота нет HTTP-эндпоинта, поэтому проверяем, что пакет
# импортируется с прод-конфигурацией (падает при некорректном ENV).
HEALTHCHECK --interval=60s --timeout=15s --retries=3 \
    CMD python -c "import app.main" || exit 1

# Точка входа — Telegram-бот (polling). HTTP-сервера в приложении нет,
# поэтому uvicorn здесь не используется (P1-12).
CMD ["python", "-m", "app.main"]
