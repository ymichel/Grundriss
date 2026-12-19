-- Baugebiete aus XPlanung-Diensten: GRZ und GFZ gelten je Baugebiet, nicht für den ganzen Plan.
-- Wird bei jedem Import des Landes ersetzt (die Historie der Pläne steht in bplan.plan).
CREATE TABLE bplan.baugebiet (
    land      char(2) NOT NULL REFERENCES meta.land (kuerzel),
    plan_id   text    NOT NULL,
    objekt_id text    NOT NULL,
    nutzung   text,
    grz       numeric(4, 2),
    gfz       numeric(4, 2),
    geom      geometry(MultiPolygon, 25833) NOT NULL,
    PRIMARY KEY (land, objekt_id)
);
CREATE INDEX baugebiet_geom_idx ON bplan.baugebiet USING gist (geom);

CREATE UNLOGGED TABLE staging.baugebiet (
    plan_id text, objekt_id text, nutzung text, grz numeric, gfz numeric, gml text
);

-- GRZ und GFZ: von Hand erfasst, sonst aus dem Baugebiet mit dem größten Anteil am Flurstück
-- (mindestens die Hälfte), sonst aus dem Plan
CREATE OR REPLACE FUNCTION bplan.plaene_flurstueck(fs_version bigint)
RETURNS TABLE (plan_id text, name text, art text, stand text, festgesetzt_am date, inhalt text,
               dokument_url text, grz numeric, gfz numeric, anteil numeric)
LANGUAGE sql STABLE AS $$
    SELECT p.plan_id, p.name, p.art, p.stand, p.festgesetzt_am, p.inhalt, p.dokument_url,
           coalesce(e.grz, b.grz, p.grz), coalesce(e.gfz, b.gfz, p.gfz),
           round((ST_Area(ST_Intersection(p.geom, f.geom)) / nullif(ST_Area(f.geom), 0))::numeric, 3)
    FROM alkis.flurstueck f
    JOIN bplan.plan_aktuell p ON ST_Intersects(p.geom, f.geom)
    LEFT JOIN bplan.festsetzung e ON e.land = p.land AND e.plan_id = p.plan_id
    LEFT JOIN LATERAL (
        SELECT g.grz, g.gfz FROM bplan.baugebiet g
        WHERE g.land = p.land AND g.plan_id = p.plan_id AND ST_Intersects(g.geom, f.geom)
          AND ST_Area(ST_Intersection(g.geom, f.geom)) >= 0.5 * ST_Area(f.geom)
        ORDER BY ST_Area(ST_Intersection(g.geom, f.geom)) DESC LIMIT 1
    ) b ON true
    WHERE f.version_id = fs_version
      AND (ST_Area(ST_Intersection(p.geom, f.geom)) >= 1
           OR ST_Area(ST_Intersection(p.geom, f.geom)) >= 0.01 * ST_Area(f.geom))
    ORDER BY p.stand = 'festgesetzt' DESC, p.stand = 'im_verfahren' DESC, p.festgesetzt_am DESC NULLS LAST
$$;
