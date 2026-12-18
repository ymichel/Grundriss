-- Grundlagen: Erweiterungen, Schemas, Importprotokoll
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE SCHEMA IF NOT EXISTS meta;    -- Importläufe
CREATE SCHEMA IF NOT EXISTS alkis;   -- Liegenschaftskataster
CREATE SCHEMA IF NOT EXISTS staging; -- Zwischentabellen der Importer

-- Ein Eintrag je Importlauf (Quelle + Land)
CREATE TABLE meta.import_lauf (
    id                  bigserial PRIMARY KEY,
    quelle              text        NOT NULL,   -- z. B. 'alkis_flurstuecke'
    land                char(2)     NOT NULL,   -- 'BE' oder 'BB'
    stichtag            date        NOT NULL,   -- Stand der Quelldaten = gueltig_von neuer Versionen
    quelle_url          text,
    rohdaten            text,                   -- Ordner der Rohdaten
    gestartet           timestamptz NOT NULL DEFAULT now(),
    beendet             timestamptz,
    status              text        NOT NULL DEFAULT 'laeuft'
                        CHECK (status IN ('laeuft', 'ok', 'fehler', 'abgebrochen')),
    anzahl_quelle       integer,                -- Objekte in der Quelle
    anzahl_neu          integer,                -- Objekt neu aufgetaucht
    anzahl_geaendert    integer,                -- neue Version eines vorhandenen Objekts
    anzahl_entfallen    integer,                -- Objekt nicht mehr in der Quelle
    anzahl_unveraendert integer,
    bemerkung           text
);
