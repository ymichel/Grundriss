"""Leser für XPlanung-Dienste (ohne Datenbank)."""

import gzip

from grundriss_importer import bplan, xplan

SEITE = """<?xml version='1.0' encoding='UTF-8'?>
<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"
 xmlns:xplan="http://www.deegree.org/xplanung/1/0">
<wfs:member><xplan:BP_Plan gml:id="P1"><xplan:gmlId>P1</xplan:gmlId><xplan:name>Plan 1</xplan:name>
<xplan:raeumlicherGeltungsbereich><gml:Polygon srsName="EPSG:25832"><gml:exterior><gml:LinearRing>
<gml:posList>0 0 1 0 1 1 0 0</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></xplan:raeumlicherGeltungsbereich>
<xplan:rechtsstand>4000</xplan:rechtsstand></xplan:BP_Plan></wfs:member>
<wfs:member><xplan:BP_Plan gml:id="P2"><xplan:gmlId>P2</xplan:gmlId></xplan:BP_Plan></wfs:member>
</wfs:FeatureCollection>"""


def test_objekte_lesen(tmp_path):
    with gzip.open(tmp_path / "seite_00000.gml.gz", "wt") as f:
        f.write(SEITE)
    (a, gml), (b, ohne) = xplan.objekte_lesen(tmp_path, "raeumlicherGeltungsbereich")
    assert a == {"gmlId": "P1", "name": "Plan 1", "rechtsstand": "4000"}
    assert "Polygon" in gml and "EPSG:25832" in gml
    assert b == {"gmlId": "P2"} and ohne is None


def test_dokument():
    assert xplan.dokument("[https://x/begr.pdf | Begruendung][https://x/plan.pdf | Rechtsplan]") == "https://x/plan.pdf"
    assert xplan.dokument("[https://x/info | Informell]") == "https://x/info"
    assert xplan.dokument(None) is None


def test_verhaeltniszahl_verwirft_erfassungsfehler():
    assert xplan.verhaeltniszahl("0.4", 1) == 0.4
    assert [xplan.verhaeltniszahl(t, 1) for t in ("4", "0", "", None, "a")] == [None] * 5


def test_stand():
    assert [bplan._xplan_stand({"rechtsstand": r}) for r in ("3000", "4000", "5000")] == ["im_verfahren", "festgesetzt", "ausser_kraft"]
