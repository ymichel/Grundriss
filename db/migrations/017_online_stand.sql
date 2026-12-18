-- Ergebnis der täglichen Prüfung, ob online ein neuerer Datenbestand vorliegt (ohne Komplett-Download)
CREATE TABLE IF NOT EXISTS meta.online_stand (
    land      char(2) NOT NULL REFERENCES meta.land(kuerzel),
    quelle    text    NOT NULL,
    geprueft  timestamptz NOT NULL DEFAULT now(),
    ergebnis  text    NOT NULL CHECK (ergebnis IN ('neuer', 'aktuell', 'unbekannt', 'fehler')),
    online    text,            -- was online gefunden wurde, z. B. „Stand 2026-11-30“ oder „3.150.002 Objekte“
    lokal     text,            -- womit verglichen wurde
    methode   text,            -- wie geprüft wurde (Datum, Anzahl als Schätzung …)
    PRIMARY KEY (land, quelle)
);
