-- ALKIS-Flurstücke mit Historie.
-- Eine Zeile je Version eines Objekts. Eine neue Version entsteht nur, wenn sich
-- der Hash aus Geometrie und Attributen ändert. gueltig_bis IS NULL = aktuelle Version.
-- (Im Konzept heißen die Spalten gültig_von/gültig_bis; hier ohne Umlaut, damit
-- sie in SQL nicht in Anführungszeichen stehen müssen.)
-- Koordinaten: ETRS89 / UTM Zone 33N (EPSG:25833), wie Berlin und Brandenburg liefern.

CREATE TABLE alkis.flurstueck (
    version_id         bigserial PRIMARY KEY,
    land               char(2)     NOT NULL CHECK (land IN ('BE', 'BB')),
    objekt_id          text        NOT NULL,  -- ALKIS-Objektidentifikator, z. B. DEBE00YY11200003
    kennzeichen        text        NOT NULL,  -- Flurstückskennzeichen (20 Stellen, mit Unterstrichen)
    gemarkung_nr       text,
    gemarkung          text,
    flur               text,
    zaehler            text,
    nenner             text,
    gemeinde_nr        text,
    gemeinde           text,
    amtliche_flaeche   numeric(14, 2),        -- m², amtliche Fläche aus dem Kataster
    entstehung         date,                  -- Zeitpunkt der Entstehung
    zustaendige_stelle text,
    alkis_beginn       date,                  -- Lebenszeitintervall (Beginn) laut ALKIS
    geom               geometry(MultiPolygon, 25833) NOT NULL,
    hash               bytea       NOT NULL,  -- sha256 über Attribute und normalisierte Geometrie
    gueltig_von        date        NOT NULL,
    gueltig_bis        date,
    import_lauf_von    bigint      NOT NULL REFERENCES meta.import_lauf (id),
    import_lauf_bis    bigint      REFERENCES meta.import_lauf (id),
    CHECK (gueltig_bis IS NULL OR gueltig_bis >= gueltig_von)
);

-- Je Objekt höchstens eine aktuelle Version
CREATE UNIQUE INDEX flurstueck_aktuell_uq ON alkis.flurstueck (land, objekt_id) WHERE gueltig_bis IS NULL;
CREATE INDEX flurstueck_objekt_idx ON alkis.flurstueck (objekt_id, gueltig_von);
CREATE INDEX flurstueck_kennzeichen_idx ON alkis.flurstueck (kennzeichen);
CREATE INDEX flurstueck_geom_aktuell_idx ON alkis.flurstueck USING gist (geom) WHERE gueltig_bis IS NULL;
CREATE INDEX flurstueck_geom_idx ON alkis.flurstueck USING gist (geom);

-- Aktueller Stand (für Steckbrief und Kacheln)
CREATE VIEW alkis.flurstueck_aktuell AS
SELECT version_id, land, objekt_id, kennzeichen, gemarkung_nr, gemarkung, flur,
       zaehler, nenner, gemeinde_nr, gemeinde, amtliche_flaeche, entstehung,
       alkis_beginn, gueltig_von, geom
FROM alkis.flurstueck
WHERE gueltig_bis IS NULL;

-- Stand zu einem Stichtag
CREATE FUNCTION alkis.flurstueck_am(stichtag date)
RETURNS SETOF alkis.flurstueck
LANGUAGE sql STABLE AS $$
    SELECT * FROM alkis.flurstueck
    WHERE gueltig_von <= stichtag AND (gueltig_bis IS NULL OR gueltig_bis > stichtag)
$$;

-- Der Hash wird nur hier berechnet, damit es genau eine Definition gibt.
-- Die Geometrie wird auf mm gerundet und normalisiert (Ring- und Punktreihenfolge),
-- damit eine reine Umsortierung durch den Dienst keine neue Version erzeugt.
CREATE FUNCTION alkis.flurstueck_hash(
    kennzeichen text, gemarkung_nr text, gemarkung text, flur text, zaehler text, nenner text,
    gemeinde_nr text, gemeinde text, amtliche_flaeche numeric, entstehung date,
    zustaendige_stelle text, alkis_beginn date, geom geometry
) RETURNS bytea
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT sha256(
        convert_to(concat_ws(E'\x1f',
            coalesce(kennzeichen, ''), coalesce(gemarkung_nr, ''), coalesce(gemarkung, ''),
            coalesce(flur, ''), coalesce(zaehler, ''), coalesce(nenner, ''),
            coalesce(gemeinde_nr, ''), coalesce(gemeinde, ''),
            coalesce(amtliche_flaeche::text, ''), coalesce(entstehung::text, ''),
            coalesce(zustaendige_stelle, ''), coalesce(alkis_beginn::text, '')
        ), 'UTF8')
        || ST_AsBinary(ST_Normalize(ST_SnapToGrid(geom, 0.001)))
    )
$$;

-- Staging für den Rohimport (UNLOGGED: schnell, wird bei jedem Lauf geleert)
CREATE UNLOGGED TABLE staging.alkis_flurstueck (
    objekt_id  text,
    properties jsonb,
    geojson    text
);
