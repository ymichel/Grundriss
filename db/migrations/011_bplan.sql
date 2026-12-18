-- Bebauungspläne (Geltungsbereiche) mit Historie.
-- Berlin: WFS bplan (festgesetzt, im Verfahren, außer Kraft), dl-de/zero-2.0
-- Brandenburg: WFS „rechtswirksame Bebauungspläne“ der Gemeinsamen Landesplanung (PLIS), dl-de/by-2.0
-- Beide Dienste liefern nur Geltungsbereich und Eckdaten, keine Festsetzungen. GRZ/GFZ bleiben leer,
-- bis eine Quelle sie maschinenlesbar liefert (XPlanung) oder sie aus der Planurkunde erfasst werden.

CREATE SCHEMA IF NOT EXISTS bplan;

CREATE TABLE bplan.plan (
    version_id      bigserial PRIMARY KEY,
    land            char(2) NOT NULL REFERENCES meta.land (kuerzel),
    plan_id         text    NOT NULL,     -- je Land eindeutig
    name            text    NOT NULL,     -- Plannummer bzw. Bezeichnung
    art             text,                 -- qualifiziert, einfach, vorhabenbezogen …
    stand           text    NOT NULL CHECK (stand IN ('festgesetzt', 'im_verfahren', 'ausser_kraft')),
    festgesetzt_am  date,
    gemeinde        text,
    inhalt          text,                 -- Kurzbeschreibung bzw. Hauptnutzung
    dokument_url    text,
    grz             numeric(4, 2),        -- zulässige GRZ, sofern bekannt
    gfz             numeric(4, 2),
    grz_quelle      text,                 -- woher die GRZ stammt (XPlanung, Planurkunde manuell …)
    attribute       jsonb   NOT NULL,
    geom            geometry(MultiPolygon, 25833) NOT NULL,
    hash            bytea   NOT NULL,
    gueltig_von     date    NOT NULL,
    gueltig_bis     date,
    import_lauf_von bigint  NOT NULL REFERENCES meta.import_lauf (id),
    import_lauf_bis bigint  REFERENCES meta.import_lauf (id),
    CHECK (gueltig_bis IS NULL OR gueltig_bis >= gueltig_von)
);
CREATE UNIQUE INDEX plan_aktuell_uq ON bplan.plan (land, plan_id) WHERE gueltig_bis IS NULL;
CREATE INDEX plan_geom_aktuell_idx ON bplan.plan USING gist (geom) WHERE gueltig_bis IS NULL;

CREATE VIEW bplan.plan_aktuell AS SELECT * FROM bplan.plan WHERE gueltig_bis IS NULL;

CREATE UNLOGGED TABLE staging.bplan (land char(2), plan_id text, attribute jsonb, geojson text);

-- Pläne, die ein Flurstück berühren (mindestens 1 m² oder 1 % der Fläche).
CREATE FUNCTION bplan.plaene_flurstueck(fs_version bigint)
RETURNS TABLE (plan_id text, name text, art text, stand text, festgesetzt_am date, inhalt text,
               dokument_url text, grz numeric, gfz numeric, anteil numeric)
LANGUAGE sql STABLE AS $$
    SELECT p.plan_id, p.name, p.art, p.stand, p.festgesetzt_am, p.inhalt, p.dokument_url, p.grz, p.gfz,
           round((ST_Area(ST_Intersection(p.geom, f.geom)) / nullif(ST_Area(f.geom), 0))::numeric, 3)
    FROM alkis.flurstueck f
    JOIN bplan.plan_aktuell p ON ST_Intersects(p.geom, f.geom)
    WHERE f.version_id = fs_version
      AND (ST_Area(ST_Intersection(p.geom, f.geom)) >= 1
           OR ST_Area(ST_Intersection(p.geom, f.geom)) >= 0.01 * ST_Area(f.geom))
    ORDER BY p.stand = 'festgesetzt' DESC, p.stand = 'im_verfahren' DESC, p.festgesetzt_am DESC NULLS LAST
$$;
