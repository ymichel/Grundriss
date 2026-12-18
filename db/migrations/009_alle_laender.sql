-- Alle 16 Bundesländer zulassen (bisher nur BE und BB).
--
-- Geometrien bleiben einheitlich in ETRS89/UTM33 (EPSG:25833), auch für Länder in Zone 32.
-- Westlich von 12° Ost wird UTM33 verzerrt (in Hessen rund +0,5 % bei Flächen). Deshalb gilt:
-- Flächenangaben kommen aus der amtlichen Fläche, Geometrieflächen nur als Verhältnis
-- (Anteil einer Zone am Flurstück), nie als absolute Quadratmeter.

CREATE TABLE meta.land (
    kuerzel char(2) PRIMARY KEY,
    schluessel char(2) NOT NULL UNIQUE,   -- Länderschlüssel (AGS)
    name text NOT NULL,
    utm_zone int NOT NULL                 -- Zone der amtlichen Daten
);
INSERT INTO meta.land VALUES
 ('SH','01','Schleswig-Holstein',32),('HH','02','Hamburg',32),('NI','03','Niedersachsen',32),
 ('HB','04','Bremen',32),('NW','05','Nordrhein-Westfalen',32),('HE','06','Hessen',32),
 ('RP','07','Rheinland-Pfalz',32),('BW','08','Baden-Württemberg',32),('BY','09','Bayern',32),
 ('SL','10','Saarland',32),('BE','11','Berlin',33),('BB','12','Brandenburg',33),
 ('MV','13','Mecklenburg-Vorpommern',33),('SN','14','Sachsen',33),('ST','15','Sachsen-Anhalt',32),
 ('TH','16','Thüringen',32);

ALTER TABLE alkis.flurstueck DROP CONSTRAINT flurstueck_land_check;
ALTER TABLE alkis.flurstueck ADD CONSTRAINT flurstueck_land_fk FOREIGN KEY (land) REFERENCES meta.land (kuerzel);
ALTER TABLE boris.brw_zone DROP CONSTRAINT brw_zone_land_check;
ALTER TABLE boris.brw_zone ADD CONSTRAINT brw_zone_land_fk FOREIGN KEY (land) REFERENCES meta.land (kuerzel);
ALTER TABLE adresse.adresse DROP CONSTRAINT adresse_land_check;
ALTER TABLE adresse.adresse ADD CONSTRAINT adresse_land_fk FOREIGN KEY (land) REFERENCES meta.land (kuerzel);


-- Nutzungsrang auch für die Kürzel anderer Länder (Hessen: W, M, MK, G, GB, GF, S, SO, SE …)
CREATE OR REPLACE FUNCTION boris.nutzung_rang(land text, code text) RETURNS int
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN land = 'BB' THEN CASE left(code, 2) WHEN '11' THEN 1 WHEN '12' THEN 2 WHEN '13' THEN 3
                                                 WHEN '14' THEN 4 WHEN '15' THEN 5 ELSE 9 END
        WHEN code LIKE 'W%' THEN 1
        WHEN code LIKE 'M%' THEN 2
        WHEN code LIKE 'GB%' THEN 5
        WHEN code IN ('GF', 'GR') THEN 9          -- Gemeinbedarfsfläche ohne Bauland, Grünland
        WHEN code LIKE 'G%' THEN 3
        WHEN code LIKE 'S-%' OR code IN ('S', 'SO', 'SE') THEN 4
        ELSE 9 END
$$;
