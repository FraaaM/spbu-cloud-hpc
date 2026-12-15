FROM python:3.12-slim

LABEL org.opencontainers.image.title="spbu-rmq-producer" \
      org.opencontainers.image.description="Periodic RabbitMQ calculation task producer with topic routing"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN adduser --disabled-password --gecos "" --uid 1000 appuser

COPY main.py .

USER 1000

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import os, sys, time; p = os.getenv('HEALTH_FILE', '/tmp/producer.healthy'); sys.exit(0 if os.path.exists(p) and (time.time() - os.path.getmtime(p)) < float(os.getenv('HEALTH_MAX_AGE_SEC', '30')) else 1)"

CMD ["python", "main.py"]
