FROM postgres:16-alpine

LABEL org.opencontainers.image.title="spbu-docker-db" \
      org.opencontainers.image.description="PostgreSQL 16 container with initial schema for Docker networking lab"

COPY init.sql /docker-entrypoint-initdb.d/01-init.sql
RUN chmod 644 /docker-entrypoint-initdb.d/01-init.sql

EXPOSE 5432

HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
    CMD pg_isready -U "${POSTGRES_USER:-notes_user}" -d "${POSTGRES_DB:-notes_db}" || exit 1
