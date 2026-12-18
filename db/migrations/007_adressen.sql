-- Adressen für die Suche.
-- Berlin: amtliche Adressen (WFS adressen_berlin). Brandenburg: Lagebezeichnungen der ALKIS-Gebäude
-- und -Flurstücke aus den LGB-Paketen (ein eigener offener Adressdatensatz existiert nicht).
-- Adressen sind nur eine Suchhilfe: sie werden je Land bei jedem Import komplett ersetzt, ohne Historie.

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE SCHEMA IF NOT EXISTS adresse;

CREATE TABLE adresse.adresse (
    id           bigserial PRIMARY KEY,
    land         char(2) NOT NULL CHECK (land IN ('BE', 'BB')),
    strasse      text    NOT NULL,
    hausnummer   text,              -- inkl. Zusatz, z. B. '12a' oder '3-5'
    plz          text,              -- nur Berlin
    ort          text,              -- Berlin: Ortsteil, Brandenburg: Gemeinde
    gemeinde     text,              -- Berlin: Bezirk
    quelle       text    NOT NULL,  -- 'adressen_berlin', 'alkis_gebaeude', 'alkis_flurstueck'
    suchtext     text    NOT NULL,  -- normalisiert für die Suche
    geom         geometry(Point, 25833) NOT NULL,
    import_lauf  bigint  NOT NULL REFERENCES meta.import_lauf (id)
);
CREATE INDEX adresse_suchtext_trgm ON adresse.adresse USING gin (suchtext gin_trgm_ops);
CREATE INDEX adresse_geom_idx ON adresse.adresse USING gist (geom);

-- Normalisierung für Suchtext und Suchbegriff: klein, ß->ss, "str." -> "strasse", Satzzeichen weg
CREATE FUNCTION adresse.normalisieren(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT trim(regexp_replace(regexp_replace(regexp_replace(
               replace(lower(coalesce(t, '')), 'ß', 'ss'),
           'str(\.|\M)', 'strasse', 'g'),
           '[^a-z0-9äöü ]+', ' ', 'g'),
           '\s+', ' ', 'g'))
$$;

-- Suche: jedes Wort muss vorkommen; Treffer mit exakt passender Hausnummer zuerst
CREATE FUNCTION adresse.suchen(begriff text, anzahl int DEFAULT 10)
RETURNS TABLE (id bigint, land char(2), strasse text, hausnummer text, plz text, ort text,
               lon double precision, lat double precision)
LANGUAGE sql STABLE AS $$
    WITH q AS (SELECT adresse.normalisieren(begriff) AS n),
         w AS (SELECT array_agg(x) AS woerter FROM q, regexp_split_to_table(q.n, ' ') x WHERE x <> '')
    SELECT a.id, a.land, a.strasse, a.hausnummer, a.plz, a.ort,
           ST_X(ST_Transform(a.geom, 4326)), ST_Y(ST_Transform(a.geom, 4326))
    FROM adresse.adresse a, q, w
    WHERE (SELECT bool_and(a.suchtext LIKE '%' || x || '%') FROM unnest(w.woerter) x)
    ORDER BY (lower(coalesce(a.hausnummer, '')) = ANY (w.woerter)) DESC,
             similarity(a.suchtext, q.n) DESC,
             a.quelle = 'alkis_flurstueck',     -- Gebäude-/Amtsadresse vor Flurstücks-Lage
             a.strasse, a.hausnummer
    LIMIT anzahl
$$;
