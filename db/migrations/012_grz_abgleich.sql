-- Zulässige GRZ je Bebauungsplan (von Hand aus der Planurkunde erfasst) und Abgleich mit der Ist-GRZ.
-- Die Erfassung liegt getrennt von bplan.plan, damit sie neue Importe des Plans übersteht.

CREATE TABLE bplan.festsetzung (
    land        char(2) NOT NULL REFERENCES meta.land (kuerzel),
    plan_id     text    NOT NULL,
    grz         numeric(4, 2) CHECK (grz > 0 AND grz <= 1),
    gfz         numeric(4, 2) CHECK (gfz > 0 AND gfz <= 10),
    quelle      text    NOT NULL DEFAULT 'Planurkunde, von Hand erfasst',
    bemerkung   text,                 -- z. B. „gilt für WA 1, WA 2 hat 0,3“
    erfasst_am  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (land, plan_id)
);

-- Pläne mit erfasster GRZ (Erfassung vor einem Wert aus der Quelle)
CREATE OR REPLACE FUNCTION bplan.plaene_flurstueck(fs_version bigint)
RETURNS TABLE (plan_id text, name text, art text, stand text, festgesetzt_am date, inhalt text,
               dokument_url text, grz numeric, gfz numeric, anteil numeric)
LANGUAGE sql STABLE AS $$
    SELECT p.plan_id, p.name, p.art, p.stand, p.festgesetzt_am, p.inhalt, p.dokument_url,
           coalesce(e.grz, p.grz), coalesce(e.gfz, p.gfz),
           round((ST_Area(ST_Intersection(p.geom, f.geom)) / nullif(ST_Area(f.geom), 0))::numeric, 3)
    FROM alkis.flurstueck f
    JOIN bplan.plan_aktuell p ON ST_Intersects(p.geom, f.geom)
    LEFT JOIN bplan.festsetzung e ON e.land = p.land AND e.plan_id = p.plan_id
    WHERE f.version_id = fs_version
      AND (ST_Area(ST_Intersection(p.geom, f.geom)) >= 1
           OR ST_Area(ST_Intersection(p.geom, f.geom)) >= 0.01 * ST_Area(f.geom))
    ORDER BY p.stand = 'festgesetzt' DESC, p.stand = 'im_verfahren' DESC, p.festgesetzt_am DESC NULLS LAST
$$;

-- Ampel: Ist-GRZ (Hauptgebäude) gegen zulässige GRZ.
-- reserve: unter 80 % ausgeschöpft, nahe: 80 bis 100 %, darueber: über 100 %.
-- Zusätzlich die GRZ II (§ 19 Abs. 4 BauNVO): Nebenanlagen dürfen 50 % mehr, höchstens 0,8.
CREATE FUNCTION bplan.ampel(ist numeric, zulaessig numeric) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN ist IS NULL OR zulaessig IS NULL THEN NULL
                WHEN ist > zulaessig THEN 'darueber'
                WHEN ist >= 0.8 * zulaessig THEN 'nahe'
                ELSE 'reserve' END
$$;

-- Ergebnis je Flurstück für die Karte, neu berechnet je Plan, sobald eine GRZ erfasst wird
CREATE TABLE bplan.grz_abgleich (
    fs_version      bigint  PRIMARY KEY REFERENCES alkis.flurstueck (version_id) ON DELETE CASCADE,
    land            char(2) NOT NULL,
    plan_id         text    NOT NULL,
    grz_zulaessig   numeric(4, 2) NOT NULL,
    grz_ist         numeric(5, 3),
    grz_ist_gesamt  numeric(5, 3),
    ausschoepfung   numeric(6, 3),    -- grz_ist / grz_zulaessig
    reserve_m2      numeric(12, 1),   -- noch überbaubare Grundfläche (negativ = darüber)
    ampel           text,
    berechnet_am    timestamptz NOT NULL DEFAULT now(),
    geom            geometry(MultiPolygon, 25833) NOT NULL
);
CREATE INDEX grz_abgleich_geom_idx ON bplan.grz_abgleich USING gist (geom);
CREATE INDEX grz_abgleich_plan_idx ON bplan.grz_abgleich (land, plan_id);

-- Flurstücke, die zu mindestens 50 % im Plan liegen, neu berechnen
CREATE FUNCTION bplan.abgleich_berechnen(p_land char(2), p_plan text) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
    DELETE FROM bplan.grz_abgleich WHERE land = p_land AND plan_id = p_plan;
    INSERT INTO bplan.grz_abgleich (fs_version, land, plan_id, grz_zulaessig, grz_ist, grz_ist_gesamt,
                                    ausschoepfung, reserve_m2, ampel, geom)
    SELECT f.version_id, p_land, p_plan, e.grz, g.grz_haupt, g.grz_gesamt,
           round(g.grz_haupt / e.grz, 3),
           round(e.grz * g.flurstueck_flaeche - g.ueberbaut_haupt, 1),
           bplan.ampel(g.grz_haupt, e.grz), f.geom
    FROM bplan.festsetzung e
    JOIN bplan.plan_aktuell p ON p.land = e.land AND p.plan_id = e.plan_id
    JOIN alkis.flurstueck_aktuell f ON f.land = p.land AND ST_Intersects(f.geom, p.geom)
    CROSS JOIN LATERAL gebaeude.ist_grz(f.version_id) g
    WHERE e.land = p_land AND e.plan_id = p_plan AND e.grz IS NOT NULL
      AND ST_Area(ST_Intersection(f.geom, p.geom)) >= 0.5 * ST_Area(f.geom)
    ON CONFLICT (fs_version) DO UPDATE SET plan_id = EXCLUDED.plan_id, grz_zulaessig = EXCLUDED.grz_zulaessig,
        grz_ist = EXCLUDED.grz_ist, grz_ist_gesamt = EXCLUDED.grz_ist_gesamt, ausschoepfung = EXCLUDED.ausschoepfung,
        reserve_m2 = EXCLUDED.reserve_m2, ampel = EXCLUDED.ampel, berechnet_am = now();
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;
