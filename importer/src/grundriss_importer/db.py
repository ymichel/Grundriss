"""Datenbankverbindung und einfache Migrationen (db/migrations/NNN_name.sql, in Reihenfolge)."""

from __future__ import annotations

import psycopg

from .config import MIGRATIONS_DIR


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, autocommit=False)


# Nach Bundesland partitionierte Tabellen (Migrationen 019 bis 021)
PARTITIONIERT = ("alkis.flurstueck", "gebaeude.gebaeude", "adresse.adresse")


def partition(tabelle: str, land: str) -> str:
    """Name der Partition eines Landes, z. B. alkis.flurstueck_be."""
    if tabelle not in PARTITIONIERT or not (len(land) == 2 and land.isascii() and land.isalpha() and land.isupper()):
        raise ValueError(f"keine Partition: {tabelle!r}, {land!r}")
    return f"{tabelle}_{land.lower()}"


def migrate(conn: psycopg.Connection) -> list[str]:
    """Wendet alle noch nicht angewendeten Migrationen an. Gibt deren Namen zurück."""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.schema_migration (
                name       text PRIMARY KEY,
                angewendet timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        cur.execute("SELECT name FROM public.schema_migration")
        erledigt = {r[0] for r in cur.fetchall()}
    conn.commit()

    neu: list[str] = []
    for datei in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if datei.name in erledigt:
            continue
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(datei.read_text(encoding="utf-8"))
            cur.execute("INSERT INTO public.schema_migration (name) VALUES (%s)", (datei.name,))
        neu.append(datei.name)
    conn.commit()
    return neu
