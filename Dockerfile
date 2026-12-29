FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_APP=wsgi:app \
    FLASK_ENV=production \
    LOG_TO_STDOUT=true

WORKDIR /app

# Create non-root runtime user
RUN groupadd --system lifelink && useradd --system --gid lifelink --home-dir /app lifelink

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY --chown=lifelink:lifelink . .

RUN mkdir -p /app/instance /app/logs && chown -R lifelink:lifelink /app/instance /app/logs

USER lifelink

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "3", "--threads", "2", "--timeout", "60", "wsgi:app"]
