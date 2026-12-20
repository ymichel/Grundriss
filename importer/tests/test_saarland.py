import gzip
import json
from datetime import date, timedelta

from grundriss_importer import bplan_sl, lod2

PLAN = b"""<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"
 xmlns:plu="http://inspire.ec.europa.eu/schemas/plu/4.0" xmlns:xlink="http://www.w3.org/1999/xlink"
 xmlns:base2="http://inspire.ec.europa.eu/schemas/base2/2.0">
<wfs:member><plu:SpatialPlan gml:id="BP_1"><plu:extent><gml:MultiSurface srsName="urn:ogc:def:crs:EPSG::25832"><gml:surfaceMember>
<gml:Polygon><gml:exterior><gml:LinearRing><gml:posList>0 0 10 0 10 10 0 10 0 0</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon>
</gml:surfaceMember></gml:MultiSurface></plu:extent><plu:officialTitle>BP_Plan_In_der_Schank__2__Aenderung</plu:officialTitle>
<plu:alternativeTitle>Nr_1</plu:alternativeTitle><plu:planTypeName xlink:href="https://x/6_1_QualifizierterBPlan"/>
<plu:processStepGeneral xlink:href="http://x/legalForce"/><plu:officialDocument xlink:href="https://x?ID=Doc_1#Doc_1"/></plu:SpatialPlan></wfs:member>
<wfs:member><plu:OfficialDocumentation gml:id="Doc_1"><plu:planDocument><base2:DocumentCitation>
<base2:link>http://geoportal.saarland.de/bplan/B\xc3\xbcro Plan.pdf</base2:link></base2:DocumentCitation></plu:planDocument></plu:OfficialDocumentation></wfs:member>
</wfs:FeatureCollection>"""

GEBAEUDE = b"""<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"
 xmlns:b="http://inspire.ec.europa.eu/schemas/bu-core3d/4.0"><wfs:member><b:Building gml:id="Building_DESLA000X">
<b:geometry3DLoD2><b:BuildingGeometry3DLoD2><b:geometryMultiSurface><gml:MultiSurface>
<gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing><gml:posList>0 0 200 10 0 200 10 8 200 0 8 200 0 0 200</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
<gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing><gml:posList>0 0 206.5 10 0 206.5 10 8 206.5 0 8 206.5 0 0 206.5</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
</gml:MultiSurface></b:geometryMultiSurface></b:BuildingGeometry3DLoD2></b:geometry3DLoD2></b:Building></wfs:member></wfs:FeatureCollection>"""


def test_plan_mit_dokument():
    dokumente = bplan_sl.dokumente_lesen(PLAN)
    (kennung, attr, gml), = bplan_sl.plaene_lesen(PLAN, "Merzig", dokumente)
    assert kennung == "BP_1" and attr["_name"] == "In der Schank 2 Aenderung"
    assert attr["_stand"] == "festgesetzt" and attr["art"] == "6_1_QualifizierterBPlan" and attr["_gemeinde"] == "Merzig"
    assert attr["_dokument"] == "https://geoportal.saarland.de/bplan/B%C3%BCro%20Plan.pdf"
    assert "posList" in gml


def test_gebaeude_aus_wfs_seite(tmp_path):
    datei = tmp_path / "seite_00000.gml.gz"
    datei.write_bytes(gzip.compress(GEBAEUDE))
    (gid, kachel, attr, wkt), = lod2.gebaeude_lesen(str(datei))
    a = json.loads(attr)
    assert (gid, kachel, a["hoehe"], a["boden_nhn"]) == ("DESLA000X", "seite_00000", 6.5, 200.0)
    assert wkt.startswith("MULTIPOLYGON(((0.000 0.000,10.000 0.000")


def test_junger_abruf_gilt_als_aktuell():
    gestern, alt = ((date.today() - timedelta(days=t)).isoformat() for t in (1, 90))
    neu = {n: {"stand": date.today().isoformat(), "groesse": 7} for n in "abc"}
    lod2.sl_stand_uebernehmen(neu, {"a": {"stand": gestern, "groesse": 7}, "b": {"stand": gestern, "groesse": 6}, "c": {"stand": alt, "groesse": 7}})
    assert [neu[n]["stand"] == gestern for n in "abc"] == [True, False, False]


def test_gebaeude_aus_getrennten_teilen(tmp_path):
    gebaeude = GEBAEUDE.replace(b'xmlns:b=', b'xmlns:bb="http://inspire.ec.europa.eu/schemas/bu-base/4.0" xmlns:x="http://www.w3.org/1999/xlink" xmlns:b=')
    koerper = gebaeude[gebaeude.index(b"<b:geometry3DLoD2>"):gebaeude.index(b"</b:Building>")]
    verweis = b'<bb:parts x:href="https://dienst/?ID=T1#T1"/><bb:parts x:href="https://dienst/?ID=T2#T2"/>'
    (tmp_path / "seite_00000.gml.gz").write_bytes(gzip.compress(gebaeude.replace(koerper, verweis)))
    (tmp_path / "teile_00000.gml.gz").write_bytes(gzip.compress(
        gebaeude.replace(b"<b:Building ", b"<b:BuildingPart ").replace(b"</b:Building>", b"</b:BuildingPart>")
        .replace(b"Building_DESLA000X", b"T1")))
    (zeile,) = lod2.gebaeude_lesen(str(tmp_path / "seite_00000.gml.gz"))
    (teil,) = lod2.gebaeude_lesen(str(tmp_path / "teile_00000.gml.gz"))
    (gid, _, attr, wkt), fehlend = lod2.teile_anfuegen(zeile, {teil[0]: json.loads(teil[2])})
    assert (gid, teil[0], fehlend) == ("DESLA000X", "T1", 1)
    assert json.loads(attr)["hoehe"] == 6.5 and len(json.loads(attr)["teile"]) == 1
    assert wkt.startswith("MULTIPOLYGON")
