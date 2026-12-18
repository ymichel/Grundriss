-- Bodenrichtwerte (BORIS) Berlin und Brandenburg, alle Stichtage.
--
-- Eine Zeile je Version einer Bodenrichtwertzone zu einem Stichtag. Der Stichtag ist
-- fachlicher Teil der Zone (jeder Jahrgang ist ein eigener Datensatz). Die Historie mit
-- gueltig_von/gueltig_bis hält fest, wann wir eine Fassung gesehen haben: wird ein
-- Jahrgang nachträglich korrigiert, entsteht eine neue Version.

CREATE SCHEMA IF NOT EXISTS boris;

CREATE TABLE boris.brw_zone (
    version_id          bigserial PRIMARY KEY,
    land                char(2)  NOT NULL CHECK (land IN ('BE', 'BB')),
    stichtag            date     NOT NULL,
    zone_id             text     NOT NULL,   -- BE: brwid, BB: Objektidentifikator BR_Bodenrichtwert
    zonen_nr            text,                -- Bodenrichtwertnummer
    zonen_name          text,                -- BB: Name der Zone
    brw                 numeric(12, 2),      -- Bodenrichtwert in €/m²
    entwicklungszustand text,                -- B, R, E, LF, SF
    nutzung             text,                -- Art der Nutzung im Klartext
    nutzung_code        text,                -- Kürzel (BE) bzw. Code BR_Art_Nutzung (BB)
    beitragszustand     text,                -- BE Klartext, BB Code (1000/2000/3000)
    gfz                 numeric(6, 2),       -- (wertrelevante) Geschossflächenzahl der Richtwertfläche
    grz                 numeric(6, 2),
    flaeche_ref         numeric(12, 2),      -- Grundstücksfläche des Richtwertgrundstücks
    tiefe_ref           numeric(8, 2),
    vollgeschosse       text,
    gemeinde            text,                -- BE: Bezirk, BB: Gemeindeschlüssel
    attribute           jsonb    NOT NULL,   -- alle Originalattribute
    geom                geometry(MultiPolygon, 25833) NOT NULL,
    hash                bytea    NOT NULL,
    gueltig_von         date     NOT NULL,
    gueltig_bis         date,
    import_lauf_von     bigint   NOT NULL REFERENCES meta.import_lauf (id),
    import_lauf_bis     bigint   REFERENCES meta.import_lauf (id),
    CHECK (gueltig_bis IS NULL OR gueltig_bis >= gueltig_von)
);

CREATE UNIQUE INDEX brw_zone_aktuell_uq ON boris.brw_zone (land, stichtag, zone_id) WHERE gueltig_bis IS NULL;
CREATE INDEX brw_zone_geom_aktuell_idx ON boris.brw_zone USING gist (geom) WHERE gueltig_bis IS NULL;
CREATE INDEX brw_zone_stichtag_idx ON boris.brw_zone (land, stichtag) WHERE gueltig_bis IS NULL;

CREATE VIEW boris.brw_zone_aktuell AS
SELECT * FROM boris.brw_zone WHERE gueltig_bis IS NULL;

-- Neuester Stichtag je Land
CREATE VIEW boris.letzter_stichtag AS
SELECT land, max(stichtag) AS stichtag FROM boris.brw_zone WHERE gueltig_bis IS NULL GROUP BY land;

-- Zonen des neuesten Stichtags (für Karte und Steckbrief)
CREATE VIEW boris.brw_zone_neuester_stichtag AS
SELECT z.* FROM boris.brw_zone z JOIN boris.letzter_stichtag l USING (land, stichtag)
WHERE z.gueltig_bis IS NULL;

CREATE FUNCTION boris.zone_hash(attribute jsonb, geom geometry) RETURNS bytea
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT sha256(convert_to(attribute::text, 'UTF8') || ST_AsBinary(ST_Normalize(ST_SnapToGrid(geom, 0.001))))
$$;

-- Staging
CREATE UNLOGGED TABLE staging.boris_brw (
    land       char(2),
    zone_id    text,
    flaeche_id text,     -- BB: Verweis auf BR_BodenrichtwertFlaeche
    attribute  jsonb,
    geojson    text      -- BE: Geometrie direkt
);
CREATE UNLOGGED TABLE staging.boris_flaeche (
    flaeche_id text,
    gml        text
);

-- Schlüssel des LGB (AdV-Bodenrichtwertmodell) im Klartext
CREATE TABLE boris.code_art_nutzung (code text PRIMARY KEY, bezeichnung text NOT NULL);
INSERT INTO boris.code_art_nutzung VALUES
 ('1100','Wohnbaufläche (W)'),('1110','Kleinsiedlungsgebiet (WS)'),('1120','reines Wohngebiet (WR)'),
 ('1130','allgemeines Wohngebiet (WA)'),('1140','besonderes Wohngebiet (WB)'),('1200','gemischte Baufläche (M)'),
 ('1210','Dorfgebiet (MD)'),('1220','Dörfliches Wohngebiet (MDW)'),('1230','Mischgebiet (MI)'),
 ('1240','Kerngebiet (MK)'),('1250','Urbanes Gebiet (MU)'),('1300','gewerbliche Baufläche (G)'),
 ('1310','Gewerbegebiet (GE)'),('1320','Industriegebiet (GI)'),('1400','Sonderbaufläche (S)'),
 ('1410','Sondergebiet für Erholung (SE)'),('1420','sonstige Sondergebiete (SO)'),
 ('1500','Baufläche für Gemeinbedarf (GB)'),('2000','landwirtschaftliche Fläche (L)'),('2100','Acker (A)'),
 ('2200','Grünland (GR)'),('2300','Erwerbsgartenbaufläche (EGA)'),('2400','Anbaufläche für Sonderkulturen (SK)'),
 ('2500','Weingarten (WG)'),('2600','Kurzumtriebsplantagen, Agroforst (KUP)'),
 ('2700','Unland, Geringstland, Bergweide, Moor (UN)'),('2800','forstwirtschaftliche Fläche (F)'),
 ('3010','private Grünfläche (PG)'),('3020','Kleingartenfläche (KGA)'),('3030','Freizeitgartenfläche (FGA)'),
 ('3040','Campingplatz (CA)'),('3050','Sportfläche (SPO)'),('3060','sonstige private Fläche (SG)'),
 ('3070','Friedhof (FH)'),('3080','Wasserfläche (WF)'),('3090','Flughafen, Flugplätze usw. (FP)'),
 ('3100','private Parkplätze, Stellplatzfläche (PP)'),('3110','Lagerfläche (LG)'),('3120','Abbauland (AB)'),
 ('3130','Gemeinbedarfsfläche, kein Bauland (GF)'),('3140','Sondernutzungsfläche (SN)'),
 ('9998','nach Quellenlage nicht zu spezifizieren');

CREATE TABLE boris.code_entwicklungszustand (code text PRIMARY KEY, kuerzel text NOT NULL, bezeichnung text NOT NULL);
INSERT INTO boris.code_entwicklungszustand VALUES
 ('1000','B','baureifes Land'),('2000','R','Rohbauland'),('3000','E','Bauerwartungsland'),
 ('4000','LF','Fläche der Land- oder Forstwirtschaft'),('5000','SF','sonstige Fläche');
