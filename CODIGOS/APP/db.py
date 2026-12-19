"""Acceso a PostgreSQL con psycopg2 (driver nativo, sin ORM).
Todas las consultas se ejecutan parametrizadas: cur.execute(sql, params)."""
import os
from contextlib import contextmanager

import psycopg2
import psycopg2.extras


def get_conn():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "salud_vital"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
    )


@contextmanager
def cursor(commit=False):
    """Cursor que devuelve filas como diccionarios. Con commit=True hace
    commit al salir; si hay error hace rollback (transacción completa)."""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_all(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def fetch_one(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def execute(sql, params=None):
    with cursor(commit=True) as cur:
        cur.execute(sql, params)
        return cur.rowcount
