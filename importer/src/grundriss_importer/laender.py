"""Landesgrenzen aus dem BKG-Dienst VG250 (dl-de/by-2.0) laden, vereinfacht für die Übersichtskarte."""

from __future__ import annotations

import json
from datetime import date

import httpx
import psycopg

URL = (
    "https://sgx.geodatenzentrum.de/wfs_vg250?SERVICE=WFS&REQUEST=GetFeature&VERSION=2.0.0"
    "&TYPENAMES=vg250:vg250_lan&OUTPUTFORMAT=application/json&SRSNAME=EPSG:4326"
)


def laden(conn: psycopg.Connection, rohdaten) -> int:
    rohdaten.mkdir(parents=True, exist_ok=True)
    datei = rohdaten / "vg250_lan.json"
    if not datei.exists():
        r = httpx.get(URL, timeout=180)
        r.raise_for_status()
        datei.write_bytes(r.content)
    fc = json.loads(datei.read_text())
    with conn.cursor() as cur:
        cur.execute("DELETE FROM meta.land_grenze")
        for f in fc["features"]:
            if f["properties"].get("gf") != 4:  # nur Landflächen, ohne Wasserflächen der Küste
                continue
            cur.execute(
                """INSERT INTO meta.land_grenze (kuerzel, geom, stand)
                   SELECT l.kuerzel, ST_Multi(ST_SimplifyPreserveTopology(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 0.002)), %s
                   FROM meta.land l WHERE l.schluessel = %s
                   ON CONFLICT (kuerzel) DO UPDATE SET geom = ST_Multi(ST_Union(meta.land_grenze.geom, EXCLUDED.geom))""",
                (json.dumps(f["geometry"]), date.today(), f["properties"]["sn_l"]),
            )
        cur.execute("SELECT count(*) FROM meta.land_grenze")
        n = cur.fetchone()[0]
    conn.commit()
    return n
