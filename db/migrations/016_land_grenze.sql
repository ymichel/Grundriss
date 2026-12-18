-- Landesgrenzen (BKG VG250, vereinfacht) für die Übersichtskarte: nicht geladene Länder verblasst zeigen
CREATE TABLE IF NOT EXISTS meta.land_grenze (
    kuerzel char(2) PRIMARY KEY REFERENCES meta.land(kuerzel),
    geom    geometry(MultiPolygon, 4326) NOT NULL,
    stand   date NOT NULL
);
