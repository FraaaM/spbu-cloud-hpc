"""HTTP-сервис точки входа для работы с базой данных PostgreSQL в сети Docker."""

from __future__ import annotations

import os
import socket
from datetime import datetime
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator

DB_HOST = os.getenv("DB_HOST", "db")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "notes_db")
DB_USER = os.getenv("DB_USER", "notes_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "notes_password")
DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "5"))

app = FastAPI(
    title="Notes Entry Point API",
    version="1.0.0",
    description="HTTP точка входа для взаимодействия с контейнером PostgreSQL.",
)


class NotePayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    content: str = Field(default="", max_length=5000)

    @field_validator("title")
    @classmethod
    def strip_and_validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Заголовок не может быть пустым.")
        return cleaned

    @field_validator("content")
    @classmethod
    def strip_content(cls, value: str) -> str:
        return value.strip()


class NoteResponse(BaseModel):
    id: int
    title: str
    content: str
    created_at: datetime


class NotesListResponse(BaseModel):
    count: int
    items: list[NoteResponse]


def get_connection() -> psycopg.Connection[dict[str, Any]]:
    """Открывает соединение с PostgreSQL по параметрам из переменных окружения."""
    return psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=DB_CONNECT_TIMEOUT,
        row_factory=dict_row,
    )


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "service": "entry-point-api",
        "container_hostname": socket.gethostname(),
        "db_host": DB_HOST,
        "endpoints": [
            "GET /health",
            "GET /notes",
            "GET /notes/{note_id}",
            "POST /notes",
            "PUT /notes/{note_id}",
            "DELETE /notes/{note_id}",
            "GET /docs",
        ],
    }


@app.get("/health")
def health() -> JSONResponse:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version() AS pg_version;")
                version_row = cur.fetchone()
                cur.execute("SELECT COUNT(*) AS total FROM notes;")
                count_row = cur.fetchone()
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ok",
                "container_hostname": socket.gethostname(),
                "database": {
                    "status": "connected",
                    "host": DB_HOST,
                    "port": DB_PORT,
                    "name": DB_NAME,
                    "version": version_row["pg_version"] if version_row else "",
                    "notes_count": count_row["total"] if count_row else 0,
                },
            },
        )
    except psycopg.Error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unavailable",
                "container_hostname": socket.gethostname(),
                "database": {
                    "status": "disconnected",
                    "host": DB_HOST,
                    "port": DB_PORT,
                    "name": DB_NAME,
                },
            },
        )


@app.get("/notes", response_model=NotesListResponse)
def list_notes(
    search: str | None = Query(default=None, max_length=150),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                if search and search.strip():
                    pattern = f"%{search.strip()}%"
                    cur.execute(
                        """
                        SELECT id, title, content, created_at
                        FROM notes
                        WHERE title ILIKE %s OR content ILIKE %s
                        ORDER BY id ASC
                        LIMIT %s OFFSET %s;
                        """,
                        (pattern, pattern, limit, offset),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, title, content, created_at
                        FROM notes
                        ORDER BY id ASC
                        LIMIT %s OFFSET %s;
                        """,
                        (limit, offset),
                    )
                rows = cur.fetchall()
        return {"count": len(rows), "items": rows}
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ошибка при обращении к базе данных.",
        ) from exc


@app.get("/notes/{note_id}", response_model=NoteResponse)
def get_note(note_id: int) -> dict[str, Any]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, content, created_at FROM notes WHERE id = %s;",
                    (note_id,),
                )
                row = cur.fetchone()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ошибка при обращении к базе данных.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Запись с id={note_id} не найдена.",
        )
    return row


@app.post("/notes", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(payload: NotePayload) -> dict[str, Any]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO notes (title, content)
                    VALUES (%s, %s)
                    RETURNING id, title, content, created_at;
                    """,
                    (payload.title, payload.content),
                )
                row = cur.fetchone()
            conn.commit()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Не удалось сохранить запись в базе данных.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось получить созданную запись.",
        )
    return row


@app.put("/notes/{note_id}", response_model=NoteResponse)
def update_note(note_id: int, payload: NotePayload) -> dict[str, Any]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE notes
                    SET title = %s, content = %s
                    WHERE id = %s
                    RETURNING id, title, content, created_at;
                    """,
                    (payload.title, payload.content, note_id),
                )
                row = cur.fetchone()
            conn.commit()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Не удалось обновить запись в базе данных.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Запись с id={note_id} не найдена.",
        )
    return row


@app.delete("/notes/{note_id}")
def delete_note(note_id: int) -> dict[str, int]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM notes WHERE id = %s RETURNING id;",
                    (note_id,),
                )
                row = cur.fetchone()
            conn.commit()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Не удалось удалить запись из базы данных.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Запись с id={note_id} не найдена.",
        )
    return {"deleted_id": row["id"]}
