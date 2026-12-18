-- Hessen liefert B-Pläne als GML aus vielen kommunalen Diensten (UTM32 oder andere Systeme)
ALTER TABLE staging.bplan ADD COLUMN IF NOT EXISTS gml text;

-- GML-Geometrie nach UTM33; ohne Bezugssystem gilt UTM32 (so fragen wir an), Fehler ergeben NULL
CREATE OR REPLACE FUNCTION bplan.aus_gml(gml text) RETURNS geometry
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE g geometry;
BEGIN
    g := ST_GeomFromGML(gml);
    IF ST_SRID(g) = 0 THEN g := ST_SetSRID(g, 25832); END IF;
    RETURN ST_Transform(g, 25833);
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END $$;
