-- Warteschlange der Daten-Seite. Eine Aktion für ein Land („Laden“, „Entfernen“ …) ist eine Gruppe aus einzelnen Schritten.
-- Zwei Spuren laufen nebeneinander: höchstens ein Download und höchstens ein Import oder Entfernen.
CREATE SEQUENCE meta.auftrag_gruppe_seq;
CREATE TABLE meta.auftrag (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    gruppe     bigint NOT NULL,
    land       char(2) NOT NULL REFERENCES meta.land (kuerzel),
    aktion     text NOT NULL CHECK (aktion IN ('laden', 'aktualisieren', 'neuladen', 'entfernen')),
    art        text,                      -- Datenart wie in meta.import_lauf.quelle, leer beim Entfernen
    phase      text NOT NULL CHECK (phase IN ('download', 'import', 'entfernen')),
    spur       text NOT NULL GENERATED ALWAYS AS (CASE WHEN phase = 'download' THEN 'download' ELSE 'datenbank' END) STORED,
    datum      date NOT NULL DEFAULT current_date,   -- Rohdaten-Ordner; bleibt beim Fortsetzen an späteren Tagen gleich
    nach       bigint[] NOT NULL DEFAULT '{}',       -- Schritte, die vorher fertig sein müssen
    rang       double precision NOT NULL,            -- Reihenfolge in der Warteschlange, kleinste zuerst
    status     text NOT NULL DEFAULT 'wartet'
               CHECK (status IN ('wartet', 'laeuft', 'pausiert', 'fertig', 'fehler', 'abgebrochen', 'uebersprungen')),
    wunsch     text CHECK (wunsch IN ('pause', 'abbruch')),   -- an einen laufenden Schritt
    meldung    text,
    pid        integer,
    erstellt   timestamptz NOT NULL DEFAULT now(),
    gestartet  timestamptz,
    beendet    timestamptz
);
CREATE INDEX auftrag_gruppe_idx ON meta.auftrag (gruppe);
CREATE INDEX auftrag_offen_idx ON meta.auftrag (spur, rang, id) WHERE status IN ('wartet', 'laeuft', 'pausiert');
