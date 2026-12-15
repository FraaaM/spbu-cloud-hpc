FROM python:3.12-slim

LABEL org.opencontainers.image.title="spbu-rmq-consumer" \
      org.opencontainers.image.description="RabbitMQ calculation consumer with structured result logging and DLQ rejection"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN adduser --disabled-password --gecos "" --uid 1000 appuser \
    && mkdir -p /var/log/consumer \
    && chown -R 1000:1000 /var/log/consumer

COPY calculator.py main.py ./

USER 1000

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import os, sys, time; p = os.getenv('HEALTH_FILE', '/tmp/consumer.healthy'); sys.exit(0 if os.path.exists(p) and (time.time() - os.path.getmtime(p)) < float(os.getenv('HEALTH_MAX_AGE_SEC', '30')) else 1)"

CMD ["python", "main.py"]
