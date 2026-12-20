from datetime import date, timedelta

import httpx
import pytest

from grundriss_importer import bplan_bw, bplan_by, bplan_nw, bplan_th

FLAECHE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}


def nw(**p):
    return bplan_nw.plan({"planTypeName.code": 1000, "planTypeName.title": "Bebauungsplan", "processStepGeneral.code": 4000,
                          "processStepGeneral.title": "rechtsverbindlich oder in Kraft (In Kraft getreten)", "officialTitle": "Am Bach", "kommune": "Stadt Rheine"}
                         | {k.replace("__", "."): v for k, v in p.items()})


def test_nw_namen_und_arten():
    a = nw(nr="_4325", planart__title="Qualifizierter BPlan (§ 30 Abs. 1 BauGB)", validFrom="1978-07-22", officialDocument="https://x.de/1", besch="erzeugt am 2026-12-12")
    assert (a["_name"], a["_art"], a["_datum"], a["_gemeinde"], a["_stand"]) == ("Am Bach", "Qualifizierter Bebauungsplan", "1978-07-22", "Rheine", "festgesetzt")
    assert a["_dokument"] == "https://x.de/1" and a["_inhalt"] is None and "besch" not in a
    assert nw(nr="171")["_name"] == "Nr. 171 Am Bach" and nw(nr="Bach")["_name"] == "Am Bach"
    assert nw(planart__title="Plan ohne Angabe der Planart")["_art"] == "Bebauungsplan"
    assert nw(officialDocument="Rechtsmängel")["_dokument"] is None


def test_nw_stand():
    a = nw(processStepGeneral__code=2400, processStepGeneral__title="wird erarbeitet (Öffentliche Auslegung)")
    assert (a["_stand"], a["_inhalt"]) == ("im_verfahren", "Öffentliche Auslegung")
    assert [nw(processStepGeneral__code=c)["_stand"] for c in (3000, 4500, 45001, 5000, 50001)] == [
        "im_verfahren", "festgesetzt", "festgesetzt", "ausser_kraft", "ausser_kraft"]


def test_nw_platzhalter_und_flaechennutzungsplan():
    assert [nw(validFrom=d)["_datum"] for d in ("1900-01-01", "0200-01-01", "9999-12-31", "1893-05-01")] == [None, None, None, "1893-05-01"]
    assert nw(planTypeName__code=2000) is None and nw(planart__code="8500") is None


def th(**p):
    [(_, a, _)] = bplan_by.plaene_lesen("thueringen", [{"properties": {"Name": "Nord", "Gemeinde": "Gera", "Rechtsstand": "4000"} | p, "geometry": FLAECHE}],
                                        bplan_th.STELLEN)
    return a


def test_th_aufgehoben():
    morgen = (date.today() + timedelta(1)).isoformat()
    assert th(Datum_Rechtskraft="1997-02-01", Datum_Aufhebung="2005-01-01")["_stand"] == "ausser_kraft"
    assert th(Datum_Rechtskraft="1997-02-01", Datum_Aufhebung=morgen)["_stand"] == "festgesetzt"
    assert th(Datum_Rechtskraft="2025-08-07", Datum_Aufhebung="2025-08-07")["_stand"] == "festgesetzt"
    assert th(Rechtsstand="4500")["_inhalt"] == "teilweise aufgehoben"


def test_stuttgart_xplanung():
    verweis = "<x:externeReferenz><x:XP_SpezExterneReferenz><x:referenzName>{}</x:referenzName><x:referenzURL>{}</x:referenzURL></x:XP_SpezExterneReferenz></x:externeReferenz>"
    inhalt = ('<w:FeatureCollection xmlns:w="http://www.opengis.net/wfs/2.0" xmlns:g="http://www.opengis.net/gml/3.2" xmlns:x="http://www.xplanung.de/xplangml/5/0">'
              "<w:member><x:BP_Plan><x:name>Gäubahnstraße</x:name><x:nummer>1866_005_bl1</x:nummer><x:raeumlicherGeltungsbereich><g:Polygon><g:exterior><g:LinearRing>"
              "<g:posList>0 0 9 0 9 9 0 0</g:posList></g:LinearRing></g:exterior></g:Polygon></x:raeumlicherGeltungsbereich>"
              + verweis.format("Rasterplan", "https://x.de/p.png") + verweis.format("Ausfertigung", "https://x.de/b.pdf")
              + "<x:planArt>1000</x:planArt><x:inkrafttretensDatum>1866-12-17</x:inkrafttretensDatum></x:BP_Plan></w:member></w:FeatureCollection>").encode()
    [(kennung, a, _)] = bplan_by.plaene_lesen("stuttgart", bplan_bw.stuttgart_lesen(inhalt), bplan_bw.STELLEN)
    assert (kennung, a["_name"], a["_datum"], a["_dokument"]) == ("stuttgart:1866_005_bl1", "Nr. 1866/005 bl1 Gäubahnstraße", "1866-12-17", "https://x.de/p.png")


@pytest.mark.parametrize("kurz_mit_hinweis", [False, True])
def test_seitenweise(kurz_mit_hinweis):
    """Drei Pläne in Seiten zu zwei. Kürzt der Dienst eine Seite und meldet weitere Pläne, darf das nicht unbemerkt bleiben."""
    def antwort(r):
        ab = int(r.url.params["ab"])
        teil = [{"geometry": FLAECHE, "properties": {"nr": i}} for i in range(3)][ab:ab + (1 if kurz_mit_hinweis else 2)]
        return httpx.Response(200, json={"features": teil, "properties": {"exceededTransferLimit": ab == 0}})

    stelle = bplan_by.Stelle("https://x.de", {}, 25832, lambda f: iter(()), seiten=("n", "ab", 2))
    with httpx.Client(transport=httpx.MockTransport(antwort)) as client:
        if kurz_mit_hinweis:
            with pytest.raises(RuntimeError):
                bplan_by._holen(client, stelle)
        else:
            assert [f["properties"]["nr"] for f in bplan_by._holen(client, stelle)] == [0, 1, 2]
