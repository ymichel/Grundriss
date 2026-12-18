-- 3D-Gebäudemodelle LoD2 (Berlin und Brandenburg) und Ist-GRZ je Flurstück.
--
-- Eine Zeile je Version eines Gebäudes (bldg:Building samt BuildingParts). Der Grundriss ist
-- die Vereinigung der GroundSurfaces, 2D in ETRS89/UTM33. Höhen in Metern: hoehe ist die
-- größte measuredHeight der Teile (Gebäudehöhe über Gelände), boden_nhn und first_nhn sind
-- absolute Höhen (DHHN2016). Historie wie bei den Flurstücken über den Hash.

CREATE SCHEMA IF NOT EXISTS gebaeude;

-- Codelisten der AdV für CityGML (repository.gdi-de.org/schemas/adv/citygml/Codelisten/)
CREATE TABLE gebaeude.code_funktion (
    code        text PRIMARY KEY,   -- z. B. 31001_1010 (Objektart_Funktion)
    bezeichnung text NOT NULL,
    herkunft    text,               -- ALKIS oder ATKIS
    -- Zuordnung für die GRZ (unsere Festlegung, nicht AdV):
    --   haupt    Gebäude, zählt zur Grundfläche nach § 19 Abs. 2 BauNVO
    --   neben    Garage, Carport, Überdachung, Schuppen, Gartenhaus, Umformer (§ 19 Abs. 4 BauNVO)
    --   sonstige Bauwerke wie Brücken, Mauern, Masten, zählen nicht
    grz_klasse  text NOT NULL CHECK (grz_klasse IN ('haupt', 'neben', 'sonstige'))
);
INSERT INTO gebaeude.code_funktion VALUES
('31001_1000','Wohngebäude','ALKIS','haupt'),
('31001_1010','Wohnhaus','ALKIS','haupt'),
('31001_1020','Wohnheim','ALKIS','haupt'),
('31001_1021','Kinderheim','ALKIS','haupt'),
('31001_1022','Seniorenheim','ALKIS','haupt'),
('31001_1023','Schwesternwohnheim','ALKIS','haupt'),
('31001_1024','Studenten-, Schülerwohnheim','ALKIS','haupt'),
('31001_1025','Schullandheim','ALKIS','haupt'),
('31001_1100','Gemischt genutztes Gebäude mit Wohnen','ALKIS','haupt'),
('31001_1110','Wohngebäude mit Gemeinbedarf','ALKIS','haupt'),
('31001_1120','Wohngebäude mit Handel und Dienstleistungen','ALKIS','haupt'),
('31001_1121','Wohn- und Verwaltungsgebäude','ALKIS','haupt'),
('31001_1122','Wohn- und Bürogebäude','ALKIS','haupt'),
('31001_1123','Wohn- und Geschäftsgebäude','ALKIS','haupt'),
('31001_1130','Wohngebäude mit Gewerbe und Industrie','ALKIS','haupt'),
('31001_1131','Wohn- und Betriebsgebäude','ALKIS','haupt'),
('31001_1210','Land- und forstwirtschaftliches Wohngebäude','ALKIS','haupt'),
('31001_1220','Land- und forstwirtschaftliches Wohn- und Betriebsgebäude','ALKIS','haupt'),
('31001_1221','Bauernhaus','ALKIS','haupt'),
('31001_1222','Wohn- und Wirtschaftsgebäude','ALKIS','haupt'),
('31001_1223','Forsthaus','ALKIS','haupt'),
('31001_1310','Gebäude zur Freizeitgestaltung','ALKIS','haupt'),
('31001_1311','Ferienhaus','ALKIS','haupt'),
('31001_1312','Wochenendhaus','ALKIS','haupt'),
('31001_1313','Gartenhaus','ALKIS','neben'),
('31001_2000','Gebäude für Wirtschaft oder Gewerbe','ALKIS','haupt'),
('31001_2010','Gebäude für Handel und Dienstleistungen','ALKIS','haupt'),
('31001_2020','Bürogebäude','ALKIS','haupt'),
('31001_2030','Kreditinstitut','ALKIS','haupt'),
('31001_2040','Versicherung','ALKIS','haupt'),
('31001_2050','Geschäftsgebäude','ALKIS','haupt'),
('31001_2051','Kaufhaus','ALKIS','haupt'),
('31001_2052','Einkaufszentrum','ALKIS','haupt'),
('31001_2053','Markthalle','ALKIS','haupt'),
('31001_2054','Laden','ALKIS','haupt'),
('31001_2055','Kiosk','ALKIS','haupt'),
('31001_2056','Apotheke','ALKIS','haupt'),
('31001_2060','Messehalle','ALKIS','haupt'),
('31001_2070','Gebäude für Beherbergung','ALKIS','haupt'),
('31001_2071','Hotel, Motel, Pension','ALKIS','haupt'),
('31001_2072','Jugendherberge','ALKIS','haupt'),
('31001_2073','Hütte (mit Übernachtungsmöglichkeit)','ALKIS','haupt'),
('31001_2074','Campingplatzgebäude','ALKIS','haupt'),
('31001_2080','Gebäude für Bewirtung','ALKIS','haupt'),
('31001_2081','Gaststätte, Restaurant','ALKIS','haupt'),
('31001_2082','Hütte (ohne Übernachtungsmöglichkeit)','ALKIS','haupt'),
('31001_2083','Kantine','ALKIS','haupt'),
('31001_2090','Freizeit- und Vergnügungsstätte','ALKIS','haupt'),
('31001_2091','Festsaal','ALKIS','haupt'),
('31001_2092','Kino','ALKIS','haupt'),
('31001_2093','Kegel-, Bowlinghalle','ALKIS','haupt'),
('31001_2094','Spielkasino','ALKIS','haupt'),
('31001_2095','Spielhalle','ALKIS','haupt'),
('31001_2100','Gebäude für Gewerbe und Industrie','ALKIS','haupt'),
('31001_2110','Produktionsgebäude','ALKIS','haupt'),
('31001_2111','Fabrik','ALKIS','haupt'),
('31001_2112','Betriebsgebäude','ALKIS','haupt'),
('31001_2113','Brauerei','ALKIS','haupt'),
('31001_2114','Brennerei','ALKIS','haupt'),
('31001_2120','Werkstatt','ALKIS','haupt'),
('31001_2121','Sägewerk','ALKIS','haupt'),
('31001_2130','Tankstelle','ALKIS','haupt'),
('31001_2131','Waschstraße, Waschanlage, Waschhalle','ALKIS','haupt'),
('31001_2140','Gebäude für Vorratshaltung','ALKIS','haupt'),
('31001_2141','Kühlhaus','ALKIS','haupt'),
('31001_2142','Speichergebäude','ALKIS','haupt'),
('31001_2143','Lagerhalle, Lagerschuppen, Lagerhaus','ALKIS','haupt'),
('31001_2150','Speditionsgebäude','ALKIS','haupt'),
('31001_2160','Gebäude für Forschungszwecke','ALKIS','haupt'),
('31001_2170','Gebäude für Grundstoffgewinnung','ALKIS','haupt'),
('31001_2171','Bergwerk','ALKIS','haupt'),
('31001_2172','Saline','ALKIS','haupt'),
('31001_2180','Gebäude für betriebliche Sozialeinrichtung','ALKIS','haupt'),
('31001_2200','Sonstiges Gebäude für Gewerbe und Industrie','ALKIS','haupt'),
('31001_2210','Mühle','ALKIS','haupt'),
('31001_2211','Windmühle','ALKIS','haupt'),
('31001_2212','Wassermühle','ALKIS','haupt'),
('31001_2213','Schöpfwerk','ALKIS','haupt'),
('31001_2220','Wetterstation','ALKIS','haupt'),
('31001_2310','Gebäude für Handel und Dienstleistung mit Wohnen','ALKIS','haupt'),
('31001_2320','Gebäude für Gewerbe und Industrie mit Wohnen','ALKIS','haupt'),
('31001_2400','Betriebsgebäude zu Verkehrsanlagen (allgemein)','ALKIS','haupt'),
('31001_2410','Betriebsgebäude für Straßenverkehr','ALKIS','haupt'),
('31001_2411','Straßenmeisterei','ALKIS','haupt'),
('31001_2412','Wartehalle','ALKIS','haupt'),
('31001_2420','Betriebsgebäude für Schienenverkehr','ALKIS','haupt'),
('31001_2421','Bahnwärterhaus','ALKIS','haupt'),
('31001_2422','Lokschuppen, Wagenhalle','ALKIS','haupt'),
('31001_2423','Stellwerk, Blockstelle','ALKIS','haupt'),
('31001_2424','Betriebsgebäude des Güterbahnhofs','ALKIS','haupt'),
('31001_2430','Betriebsgebäude für Flugverkehr','ALKIS','haupt'),
('31001_2431','Flugzeughalle','ALKIS','haupt'),
('31001_2440','Betriebsgebäude für Schiffsverkehr','ALKIS','haupt'),
('31001_2441','Werft (Halle)','ALKIS','haupt'),
('31001_2442','Dock (Halle)','ALKIS','haupt'),
('31001_2443','Betriebsgebäude zur Schleuse','ALKIS','haupt'),
('31001_2444','Bootshaus','ALKIS','haupt'),
('31001_2450','Betriebsgebäude zur Seilbahn','ALKIS','haupt'),
('31001_2451','Spannwerk zur Drahtseilbahn','ALKIS','haupt'),
('31001_2460','Gebäude zum Parken','ALKIS','haupt'),
('31001_2461','Parkhaus','ALKIS','haupt'),
('31001_2462','Parkdeck','ALKIS','haupt'),
('31001_2463','Garage','ALKIS','neben'),
('31001_2464','Fahrzeughalle','ALKIS','haupt'),
('31001_2500','Gebäude zur Versorgung','ALKIS','haupt'),
('31001_2501','Gebäude zur Energieversorgung','ALKIS','haupt'),
('31001_2510','Gebäude zur Wasserversorgung','ALKIS','haupt'),
('31001_2511','Wasserwerk','ALKIS','haupt'),
('31001_2512','Pumpstation','ALKIS','haupt'),
('31001_2513','Wasserbehälter','ALKIS','haupt'),
('31001_2520','Gebäude zur Elektrizitätsversorgung','ALKIS','haupt'),
('31001_2521','Elektrizitätswerk','ALKIS','haupt'),
('31001_2522','Umspannwerk','ALKIS','haupt'),
('31001_2523','Umformer','ALKIS','neben'),
('31001_2527','Reaktorgebäude','ALKIS','haupt'),
('31001_2528','Turbinenhaus','ALKIS','haupt'),
('31001_2529','Kesselhaus','ALKIS','haupt'),
('31001_2540','Gebäude für Fernmeldewesen','ALKIS','haupt'),
('31001_2560','Gebäude an unterirdischen Leitungen','ALKIS','haupt'),
('31001_2570','Gebäude zur Gasversorgung','ALKIS','haupt'),
('31001_2571','Gaswerk','ALKIS','haupt'),
('31001_2580','Heizwerk','ALKIS','haupt'),
('31001_2590','Gebäude zur Versorgungsanlage','ALKIS','haupt'),
('31001_2591','Pumpwerk (nicht für Wasserversorgung)','ALKIS','haupt'),
('31001_2600','Gebäude zur Entsorgung','ALKIS','haupt'),
('31001_2610','Gebäude zur Abwasserbeseitigung','ALKIS','haupt'),
('31001_2611','Gebäude der Kläranlage','ALKIS','haupt'),
('31001_2612','Toilette','ALKIS','haupt'),
('31001_2620','Gebäude zur Abfallbehandlung','ALKIS','haupt'),
('31001_2621','Müllbunker','ALKIS','haupt'),
('31001_2622','Gebäude zur Müllverbrennung','ALKIS','haupt'),
('31001_2623','Gebäude der Abfalldeponie','ALKIS','haupt'),
('31001_2700','Gebäude für Land- und Forstwirtschaft','ALKIS','haupt'),
('31001_2720','Land- und forstwirtschaftliches Betriebsgebäude','ALKIS','haupt'),
('31001_2721','Scheune','ALKIS','haupt'),
('31001_2723','Schuppen','ALKIS','neben'),
('31001_2724','Stall','ALKIS','haupt'),
('31001_2726','Scheune und Stall','ALKIS','haupt'),
('31001_2727','Stall für Tiergroßhaltung','ALKIS','haupt'),
('31001_2728','Reithalle','ALKIS','haupt'),
('31001_2729','Wirtschaftsgebäude','ALKIS','haupt'),
('31001_2732','Almhütte','ALKIS','haupt'),
('31001_2735','Jagdhaus, Jagdhütte','ALKIS','haupt'),
('31001_2740','Treibhaus, Gewächshaus','ALKIS','haupt'),
('31001_2741','Treibhaus','ALKIS','haupt'),
('31001_2742','Gewächshaus, verschiebbar','ALKIS','haupt'),
('31001_3000','Gebäude für öffentliche Zwecke','ALKIS','haupt'),
('31001_3010','Verwaltungsgebäude','ALKIS','haupt'),
('31001_3011','Parlament','ALKIS','haupt'),
('31001_3012','Rathaus','ALKIS','haupt'),
('31001_3013','Post','ALKIS','haupt'),
('31001_3014','Zollamt','ALKIS','haupt'),
('31001_3015','Gericht','ALKIS','haupt'),
('31001_3016','Botschaft, Konsulat','ALKIS','haupt'),
('31001_3017','Kreisverwaltung','ALKIS','haupt'),
('31001_3018','Bezirksregierung','ALKIS','haupt'),
('31001_3019','Finanzamt','ALKIS','haupt'),
('31001_3020','Gebäude für Bildung und Forschung','ALKIS','haupt'),
('31001_3021','Allgemein bildende Schule','ALKIS','haupt'),
('31001_3022','Berufsbildende Schule','ALKIS','haupt'),
('31001_3023','Hochschulgebäude (Fachhochschule, Universität)','ALKIS','haupt'),
('31001_3024','Forschungsinstitut','ALKIS','haupt'),
('31001_3030','Gebäude für kulturelle Zwecke','ALKIS','haupt'),
('31001_3031','Schloss','ALKIS','haupt'),
('31001_3032','Theater, Oper','ALKIS','haupt'),
('31001_3033','Konzertgebäude','ALKIS','haupt'),
('31001_3034','Museum','ALKIS','haupt'),
('31001_3035','Rundfunk, Fernsehen','ALKIS','haupt'),
('31001_3036','Veranstaltungsgebäude','ALKIS','haupt'),
('31001_3037','Bibliothek, Bücherei','ALKIS','haupt'),
('31001_3038','Burg, Festung','ALKIS','haupt'),
('31001_3040','Gebäude für religiöse Zwecke','ALKIS','haupt'),
('31001_3041','Kirche','ALKIS','haupt'),
('31001_3042','Synagoge','ALKIS','haupt'),
('31001_3043','Kapelle','ALKIS','haupt'),
('31001_3044','Gemeindehaus','ALKIS','haupt'),
('31001_3045','Gotteshaus','ALKIS','haupt'),
('31001_3046','Moschee','ALKIS','haupt'),
('31001_3047','Tempel','ALKIS','haupt'),
('31001_3048','Kloster','ALKIS','haupt'),
('31001_3050','Gebäude für Gesundheitswesen','ALKIS','haupt'),
('31001_3051','Krankenhaus','ALKIS','haupt'),
('31001_3052','Heilanstalt, Pflegeanstalt, Pflegestation','ALKIS','haupt'),
('31001_3053','Ärztehaus, Poliklinik','ALKIS','haupt'),
('31001_3054','Rettungswache','ALKIS','haupt'),
('31001_3060','Gebäude für soziale Zwecke','ALKIS','haupt'),
('31001_3061','Jugendfreizeitheim','ALKIS','haupt'),
('31001_3062','Freizeit-, Vereinsheim, Dorfgemeinschafts-, Bürgerhaus','ALKIS','haupt'),
('31001_3063','Seniorenfreizeitstätte','ALKIS','haupt'),
('31001_3064','Obdachlosenheim','ALKIS','haupt'),
('31001_3065','Kinderkrippe, Kindergarten, Kindertagesstätte','ALKIS','haupt'),
('31001_3066','Asylbewerberheim','ALKIS','haupt'),
('31001_3070','Gebäude für Sicherheit und Ordnung','ALKIS','haupt'),
('31001_3071','Polizei','ALKIS','haupt'),
('31001_3072','Feuerwehr','ALKIS','haupt'),
('31001_3073','Kaserne','ALKIS','haupt'),
('31001_3074','Schutzbunker','ALKIS','haupt'),
('31001_3075','Justizvollzugsanstalt','ALKIS','haupt'),
('31001_3080','Friedhofsgebäude','ALKIS','haupt'),
('31001_3081','Trauerhalle','ALKIS','haupt'),
('31001_3082','Krematorium','ALKIS','haupt'),
('31001_3090','Empfangsgebäude','ALKIS','haupt'),
('31001_3091','Bahnhofsgebäude','ALKIS','haupt'),
('31001_3092','Flughafengebäude','ALKIS','haupt'),
('31001_3094','Gebäude zum U-Bahnhof','ALKIS','haupt'),
('31001_3095','Gebäude zum S-Bahnhof','ALKIS','haupt'),
('31001_3097','Gebäude zum Busbahnhof','ALKIS','haupt'),
('31001_3098','Empfangsgebäude Schifffahrt','ALKIS','haupt'),
('31001_3100','Gebäude für öffentliche Zwecke mit Wohnen','ALKIS','haupt'),
('31001_3200','Gebäude für Erholungszwecke','ALKIS','haupt'),
('31001_3210','Gebäude für Sportzwecke','ALKIS','haupt'),
('31001_3211','Sport-, Turnhalle','ALKIS','haupt'),
('31001_3212','Gebäude zum Sportplatz','ALKIS','haupt'),
('31001_3220','Badegebäude','ALKIS','haupt'),
('31001_3221','Hallenbad','ALKIS','haupt'),
('31001_3222','Gebäude im Freibad','ALKIS','haupt'),
('31001_3230','Gebäude im Stadion','ALKIS','haupt'),
('31001_3240','Gebäude für Kurbetrieb','ALKIS','haupt'),
('31001_3241','Badegebäude für medizinische Zwecke','ALKIS','haupt'),
('31001_3242','Sanatorium','ALKIS','haupt'),
('31001_3260','Gebäude im Zoo','ALKIS','haupt'),
('31001_3261','Empfangsgebäude des Zoos','ALKIS','haupt'),
('31001_3262','Aquarium, Terrarium, Voliere','ALKIS','haupt'),
('31001_3263','Tierschauhaus','ALKIS','haupt'),
('31001_3264','Stall im Zoo','ALKIS','haupt'),
('31001_3270','Gebäude im botanischen Garten','ALKIS','haupt'),
('31001_3271','Empfangsgebäude des botanischen Gartens','ALKIS','haupt'),
('31001_3272','Gewächshaus (Botanik)','ALKIS','haupt'),
('31001_3273','Pflanzenschauhaus','ALKIS','haupt'),
('31001_3280','Gebäude für andere Erholungseinrichtung','ALKIS','haupt'),
('31001_3281','Schutzhütte','ALKIS','haupt'),
('31001_3290','Touristisches Informationszentrum','ALKIS','haupt'),
('31001_9998','Nach Quellenlage nicht zu spezifizieren','ALKIS','haupt'),
('51001_1001','Wasserturm','ALKIS-ATKIS','sonstige'),
('51001_1002','Kirchturm','ALKIS-ATKIS','sonstige'),
('51001_1003','Aussichtsturm','ALKIS-ATKIS','sonstige'),
('51001_1004','Kontrollturm','ALKIS-ATKIS','sonstige'),
('51001_1005','Kühlturm','ALKIS-ATKIS','sonstige'),
('51001_1006','Leuchtturm','ALKIS-ATKIS','sonstige'),
('51001_1007','Feuerwachturm','ALKIS-ATKIS','sonstige'),
('51001_1008','Sende-,Funkturm','ALKIS-ATKIS','sonstige'),
('51001_1009','Stadt-,Torturm','ALKIS-ATKIS','sonstige'),
('51001_1010','Förderturm','ALKIS-ATKIS','sonstige'),
('51001_1011','Bohrturm','ALKIS','sonstige'),
('51001_1012','Schloss-, Burgturm','ALKIS-ATKIS','sonstige'),
('51001_9998','Nach Quellenlage nicht zu spezifizieren','ALKIS-ATKIS','sonstige'),
('51001_9999','Sonstiges','ALKIS-ATKIS','sonstige'),
('51002_1215','Biogasanlage','ALKIS','sonstige'),
('51002_1220','Windrad','ALKIS-ATKIS','sonstige'),
('51002_1230','Solarzellen','ALKIS','sonstige'),
('51002_1250','Mast','ALKIS','sonstige'),
('51002_1251','Freileitungsmast','ATKIS','sonstige'),
('51002_1260','Funkmast','ALKIS-ATKIS','sonstige'),
('51002_1280','Radioteleskop','ALKIS-ATKIS','sonstige'),
('51002_1290','Schornstein','ALKIS-ATKIS','sonstige'),
('51002_1330','Kran','ALKIS','sonstige'),
('51002_1331','Drehkran','ALKIS','sonstige'),
('51002_1332','Portalkran','ALKIS','sonstige'),
('51002_1333','Laufkran','ALKIS','sonstige'),
('51002_1350','Hochofen','ALKIS','sonstige'),
('51002_1400','Umformer','ALKIS','sonstige'),
('51002_9999','Sonstiges','ALKIS','sonstige'),
('51003_1201','Silo','ALKIS','sonstige'),
('51003_1205','Tank','ALKIS','sonstige'),
('51003_1206','Gasometer','ALKIS','sonstige'),
('51003_9999','Sonstiges','ALKIS','sonstige'),
('51006_1430','Zuschauertribüne','ALKIS-ATKIS','sonstige'),
('51006_1431','Zuschauertribüne, überdacht','ALKIS','sonstige'),
('51006_1432','Zuschauertribüne, nicht überdacht','ALKIS','sonstige'),
('51006_1440','Stadion','ALKIS-ATKIS','sonstige'),
('51006_1441','Stadion, überdacht','ALKIS-ATKIS','sonstige'),
('51006_1442','Stadion, nicht überdacht','ALKIS-ATKIS','sonstige'),
('51006_1470','Sprungschanze (Anlauf)','ALKIS-ATKIS','sonstige'),
('51006_1490','Gradierwerk','ALKIS-ATKIS','sonstige'),
('51006_9999','Sonstiges','ALKIS','sonstige'),
('51007_1110','Aquädukt','ATKIS','sonstige'),
('51007_1210','Wachturm','ALKIS-ATKIS','sonstige'),
('51007_1400','Befestigung (Burgruine)','ALKIS','sonstige'),
('51007_1500','Historische Mauer','ALKIS-ATKIS','sonstige'),
('51007_1510','Stadtmauer','ALKIS','sonstige'),
('51007_1520','Sonstige historische Mauer','ALKIS','sonstige'),
('51007_9999','Sonstiges','ALKIS','sonstige'),
('51009_1610','Überdachung','ALKIS','neben'),
('51009_1611','Carport','ALKIS','neben'),
('51009_1700','Mauer','ATKIS','sonstige'),
('51009_1750','Denkmal','ALKIS','sonstige'),
('51009_9999','Sonstiges','ALKIS','sonstige'),
('52003_1010','Schiffshebewerk','ATKIS','sonstige'),
('52003_1020','Kammerschleuse','ATKIS','sonstige'),
('53001_1800','Brücke','ATKIS','sonstige'),
('53001_1806','Drehbrücke','ATKIS','sonstige'),
('53001_1807','Hebebrücke','ATKIS','sonstige'),
('53001_1808','Zugbrücke','ATKIS','sonstige'),
('53001_1830','Hochbahn, Hochstraße','ATKIS','sonstige'),
('53001_1890','Schleusenkammer','ATKIS','sonstige'),
('53009_2030','Staumauer','ATKIS','sonstige'),
('53009_2050','Wehr','ATKIS','sonstige'),
('53009_2060','Sicherheitstor','ATKIS','sonstige'),
('53009_2070','Siel','ATKIS','sonstige'),
('53009_2080','Sperrwerk','ATKIS','sonstige'),
('53009_2090','Schöpfwerk','ATKIS','sonstige');

CREATE TABLE gebaeude.code_dachform (code text PRIMARY KEY, bezeichnung text NOT NULL);
INSERT INTO gebaeude.code_dachform VALUES ('1000','Flachdach'),('2100','Pultdach'),('2200','Versetztes Pultdach'),('3100','Satteldach'),('3200','Walmdach'),('3300','Krüppelwalmdach'),('3400','Mansardendach'),('3500','Zeltdach'),('3600','Kegeldach'),('3700','Kuppeldach'),('3800','Sheddach'),('3900','Bogendach'),('4000','Turmdach'),('5000','Mischform'),('9999','Sonstiges');

CREATE TABLE gebaeude.gebaeude (
    version_id      bigserial PRIMARY KEY,
    land            char(2) NOT NULL REFERENCES meta.land (kuerzel),
    gebaeude_id     text    NOT NULL,     -- gml:id, entspricht dem ALKIS-Objektidentifikator
    kachel          text    NOT NULL,     -- Name der Quell-Kachel (für Teilläufe)
    funktion        text,                 -- Code, siehe code_funktion
    dachform        text,                 -- Code des Gebäudes bzw. des größten Teils
    hoehe           numeric(7, 2),        -- größte Gebäudehöhe über Gelände in m
    boden_nhn       numeric(7, 2),        -- tiefster Punkt der Grundfläche, m über NHN
    first_nhn       numeric(7, 2),        -- höchster Punkt des Dachs, m über NHN
    grundflaeche    numeric(12, 2),       -- Fläche des Grundrisses in m²
    teile           integer NOT NULL,     -- Anzahl BuildingParts (0 = ohne Teile)
    attribute       jsonb   NOT NULL,     -- alle gelesenen Angaben samt Teilen
    geom            geometry(MultiPolygon, 25833) NOT NULL,
    hash            bytea   NOT NULL,
    gueltig_von     date    NOT NULL,
    gueltig_bis     date,
    import_lauf_von bigint  NOT NULL REFERENCES meta.import_lauf (id),
    import_lauf_bis bigint  REFERENCES meta.import_lauf (id),
    CHECK (gueltig_bis IS NULL OR gueltig_bis >= gueltig_von)
);

CREATE UNIQUE INDEX gebaeude_aktuell_uq ON gebaeude.gebaeude (land, gebaeude_id) WHERE gueltig_bis IS NULL;
CREATE INDEX gebaeude_geom_aktuell_idx ON gebaeude.gebaeude USING gist (geom) WHERE gueltig_bis IS NULL;
CREATE INDEX gebaeude_kachel_idx ON gebaeude.gebaeude (land, kachel) WHERE gueltig_bis IS NULL;

CREATE VIEW gebaeude.gebaeude_aktuell AS
SELECT g.*, f.bezeichnung AS funktion_text, coalesce(f.grz_klasse, 'haupt') AS grz_klasse,
       d.bezeichnung AS dachform_text
FROM gebaeude.gebaeude g
LEFT JOIN gebaeude.code_funktion f ON f.code = g.funktion
LEFT JOIN gebaeude.code_dachform d ON d.code = g.dachform
WHERE g.gueltig_bis IS NULL;

CREATE FUNCTION gebaeude.hash(attribute jsonb, geom geometry) RETURNS bytea
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT sha256(convert_to(attribute::text, 'UTF8') || ST_AsBinary(ST_Normalize(ST_SnapToGrid(geom, 0.001))))
$$;

CREATE UNLOGGED TABLE staging.lod2 (
    gebaeude_id text,
    kachel      text,
    attribute   jsonb,
    wkt         text
);

-- Ist-GRZ eines Flurstücks aus den LoD2-Grundrissen.
-- grz_haupt:  Grundfläche der Hauptgebäude / Flurstücksfläche (vergleichbar mit GRZ nach § 19 Abs. 2 BauNVO)
-- grz_gesamt: zusätzlich Garagen, Carports, Überdachungen, Schuppen (Teil von § 19 Abs. 4 BauNVO).
--             Zufahrten, Stellplätze und Terrassen fehlen in LoD2, die echte GRZ II liegt also höher.
-- Überlappungen werden vereinigt, nichts doppelt gezählt. Splitter unter 0,5 m² (gemeinsame
-- Grenzwände, Lageungenauigkeit) werden ignoriert.
CREATE FUNCTION gebaeude.ist_grz(fs_version bigint)
RETURNS TABLE (
    flurstueck_flaeche numeric, ueberbaut_haupt numeric, ueberbaut_gesamt numeric,
    grz_haupt numeric, grz_gesamt numeric, anzahl integer, hoehe_max numeric, gebaeude jsonb
)
LANGUAGE sql STABLE AS $$
    -- Anteile werden auf die Geometriefläche bezogen und mit der amtlichen Fläche hochgerechnet,
    -- damit die Verzerrung von UTM33 westlich von 12° Ost herausfällt.
    WITH fs AS (
        SELECT geom, coalesce(amtliche_flaeche, ST_Area(geom)) AS flaeche,
               coalesce(amtliche_flaeche, ST_Area(geom)) / nullif(ST_Area(geom), 0) AS faktor
        FROM alkis.flurstueck WHERE version_id = fs_version
    ), g AS (
        SELECT b.*, ST_Intersection(b.geom, fs.geom) AS schnitt
        FROM gebaeude.gebaeude_aktuell b, fs
        WHERE ST_Intersects(b.geom, fs.geom) AND b.grz_klasse <> 'sonstige'
    ), t AS (
        SELECT g.*, ST_Area(schnitt) AS anteil FROM g WHERE ST_Area(schnitt) >= 0.5
    ), summe AS (
        SELECT coalesce(ST_Area(ST_Union(t.schnitt) FILTER (WHERE t.grz_klasse = 'haupt')), 0) AS haupt,
               coalesce(ST_Area(ST_Union(t.schnitt)), 0) AS gesamt
        FROM t
    )
    SELECT fs.flaeche,
           round((s.haupt * fs.faktor)::numeric, 1),
           round((s.gesamt * fs.faktor)::numeric, 1),
           round((s.haupt * fs.faktor / fs.flaeche)::numeric, 3),
           round((s.gesamt * fs.faktor / fs.flaeche)::numeric, 3),
           count(t.version_id)::integer,
           max(t.hoehe),
           coalesce(jsonb_agg(jsonb_build_object(
               'id', t.gebaeude_id, 'funktion', coalesce(t.funktion_text, t.funktion), 'klasse', t.grz_klasse,
               'dachform', coalesce(t.dachform_text, t.dachform), 'hoehe', t.hoehe,
               'grundflaeche', t.grundflaeche, 'auf_flurstueck', round((t.anteil * fs.faktor)::numeric, 1)
           ) ORDER BY t.anteil DESC) FILTER (WHERE t.version_id IS NOT NULL), '[]')
    FROM fs CROSS JOIN summe s LEFT JOIN t ON true
    GROUP BY fs.flaeche, fs.faktor, s.haupt, s.gesamt
$$;
