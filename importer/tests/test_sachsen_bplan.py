import json

import pytest

from grundriss_importer import bplan_by, bplan_sn

FLAECHE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}


def lesen(stelle, *eigenschaften):
    features = [{"properties": p, "geometry": FLAECHE} for p in eigenschaften]
    return {k: a for k, a, _ in bplan_by.plaene_lesen(stelle, features, bplan_sn.STELLEN)}


def test_chemnitz_stand_und_datum():
    p = lesen("chemnitz", {"ID": 1, "VNR": "1991/005/00", "TITEL_VERFAHREN": "Wohnen ", "STATUS": "D", "RECHTSKRAFT": "13.04.2016\n25.01.2019", "BPLANART": "QB"},
              {"ID": 2, "STATUS": "D", "RECHTSKRAFT": "27.03.2013 unwirksam"}, {"ID": 3, "STATUS": "E", "RECHTSKRAFT": "01.07.2009"},
              {"ID": 4, "STATUS": "B", "TYP": "V", "SATZUNG": "24.06.1992"})
    a = p["chemnitz:1"]
    assert (a["_name"], a["_stand"], a["_datum"], a["_art"]) == ("1991/005/00 Wohnen", "festgesetzt", "2019-01-25", "Qualifizierter Bebauungsplan")
    assert [p[f"chemnitz:{i}"]["_stand"] for i in (2, 3, 4)] == ["ausser_kraft", "ausser_kraft", "im_verfahren"]
    assert "_datum" not in p["chemnitz:2"] and p["chemnitz:4"]["_art"] == "Vorhabenbezogener Bebauungsplan"


def test_dresden_gml():
    inhalt = b"""<w:FeatureCollection xmlns:w="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:c="c"><w:member><c:L354>
    <c:PrimaryGeometry><gml:Polygon><gml:exterior><gml:LinearRing><gml:posList>0 0 9 0 9 9 0 0</gml:posList></gml:LinearRing></gml:exterior>
    <gml:interior><gml:LinearRing><gml:posList>1 1 2 1 2 2 1 1</gml:posList></gml:LinearRing></gml:interior></gml:Polygon></c:PrimaryGeometry>
    <c:id>542</c:id><c:schluessel>001</c:schluessel><c:verfahrensartdetail>\xc2\xa7 30 Abs. 1 BauGB</c:verfahrensartdetail><c:name1>Hellerau</c:name1>
    <c:name2>-</c:name2><c:plan_stand>In Kraft getreten</c:plan_stand><c:ab_dat>1997-02-13T00:00:00</c:ab_dat><c:kis_transfer_date>x</c:kis_transfer_date>
    </c:L354></w:member></w:FeatureCollection>"""
    [(kennung, a, geo)] = bplan_by.plaene_lesen("dresden", bplan_sn.gml_lesen(inhalt), bplan_sn.STELLEN)
    assert kennung == "dresden:542" and len(json.loads(geo)["coordinates"][0]) == 2 and "kis_transfer_date" not in a
    assert (a["_name"], a["_art"], a["_datum"], a["_stand"]) == ("Nr. 001 Hellerau", "Qualifizierter Bebauungsplan", "1997-02-13", "festgesetzt")
    with pytest.raises(SyntaxError):
        bplan_sn.gml_lesen(inhalt[:-40])


def test_dresden_ende_der_auslegung_ist_nicht_das_ende_des_plans():
    a = lesen("dresden", {"id": "1", "plan_stand": "Öffentliche Auslegung", "ab_dat": "2022-02-18T00:00:00", "bis_dat": "2022-03-29T00:00:00"})["dresden:1"]
    assert (a["_stand"], a["_inhalt"]) == ("im_verfahren", "Öffentliche Auslegung (2022)") and "_datum" not in a


def test_zwickau_arten():
    p = lesen("zwickau", {"key01": "BPlan704", "bezeichnung": "Ergänzungssatzung  - Pölbitz", "gebietsart": " Wohngebiet", "inkraft": "2019-10-30", "ebene": "61-F_AbgrenzungSatzung"},
              {"key01": "BPlan004", "bezeichnung": "VE-Plan  Zwickau", "inkraft": "1777-07-07", "ebene": "61-F_BPlanSondergebiete"})
    a = p["zwickau:704"]
    assert (a["_name"], a["_art"], a["_inhalt"]) == ("Nr. 704 Ergänzungssatzung - Pölbitz", "Ergänzungssatzung", "Wohngebiet")
    assert p["zwickau:004"]["_art"] == "Vorhaben- und Erschließungsplan" and "_datum" not in p["zwickau:004"]
