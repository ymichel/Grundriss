import io
import zipfile

import httpx
import pytest

from grundriss_importer import bplan_bw, bw_opendata, lod2


def test_paketpfade_aus_kartenkachel():
    kachel = (b'\x1a{"name": "Guendelwangen", "types": [{"type": "NAS", "downloadURL": "/data/alkis/ALKIS-oE_086735_G\\u00fcndelwangen_nas.zip"}, '
              b'{"type": "Shape", "downloadURL": "/data/alkis/ALKIS-oE_086735_G\\u00fcndelwangen_shp.zip"}]}"\xbb\x01'
              b'{"downloadURL": "/data/lod2/LoD2_32_509_5366_2_bw.zip"}')
    assert bw_opendata.pfade(kachel, bw_opendata.FLURSTUECKE) == {"086735": "/data/alkis/ALKIS-oE_086735_Gündelwangen_shp.zip"}
    assert bw_opendata.pfade(kachel, lod2.BW_LOD2) == {"LoD2_32_509_5366_2_bw": "/data/lod2/LoD2_32_509_5366_2_bw.zip"}


def _zip(*namen):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in namen:
            z.writestr(n, "x")
    return b.getvalue()


def test_nur_flurstuecke_behalten():
    klein = bw_opendata.nur_flurstuecke(_zip("flurstueck.shp", "flurstueck.dbf", "flurstueck.shx", "flurstueck.prj", "praesentation.dbf"))
    assert sorted(zipfile.ZipFile(io.BytesIO(klein)).namelist()) == ["flurstueck.dbf", "flurstueck.prj", "flurstueck.shp", "flurstueck.shx"]
    with pytest.raises(RuntimeError):
        bw_opendata.nur_flurstuecke(_zip("grenzpunkt.shp"))


def test_hauskoordinaten(tmp_path):
    kopf = "str;hnr;adz;gmd;zone;ostwert;nordwert"
    with zipfile.ZipFile(tmp_path / "hk_bw.zip", "w") as z:
        z.writestr(bw_opendata.ADRESSEN_DATEI, f"{kopf}\nEisinger Straße;13;1;Kieselbronn;32;481743.290;5420296.300\n"
                   "Am \"Rain\";2;a;Ulm;32;1;2\n;7;;Ulm;32;1;2\n")
    assert list(bw_opendata.adressen_lesen(tmp_path)) == [
        ("Eisinger Straße", "13/1", "Kieselbronn", "481743.290", "5420296.300"), ('Am "Rain"', "2a", "Ulm", "1", "2")]


AROK = {"UUID": "{A-1}", "bezeich": "Steinfeld ", "ergaenz": "1.Änderung", "arokstatus": 0, "art_t": "qualifiziert", "ars_t": "Achern",
        "inkraft": "1977-02-07", "inkraft_2": "2003-02-07", "nutzung": "WA,VF", "bearbeiter": "Muster", "bemerk": None}


def test_bplan_datum_und_name():
    kennung, a = bplan_bw.plan(AROK)
    assert kennung == "A-1" and "bearbeiter" not in a and "UUID" not in a
    assert (a["_name"], a["_datum"], a["_stand"], a["_inhalt"]) == ("Steinfeld, 1.Änderung", "2003-02-07", "festgesetzt", "WA,VF")
    _, a = bplan_bw.plan({**AROK, "ergaenz": "0. Erstfassung", "arokstatus": 2, "inkraft": "9999-01-01", "inkraft_2": "1899-12-30"})
    assert (a["_name"], a["_datum"], a["_stand"]) == ("Steinfeld", None, "im_verfahren")


def test_bplan_fehlender_bezirk_wird_abgelehnt(tmp_path, monkeypatch):
    inhalt = io.BytesIO()
    with zipfile.ZipFile(inhalt, "w") as z:
        z.writestr("a.gml", "<wfs:member>")
        z.writestr("b.gml", "<wfs:member>")
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=inhalt.getvalue())))
    monkeypatch.setattr(bplan_bw.httpx, "stream", lambda m, url, **kw: client.stream(m, url))
    monkeypatch.setattr(bplan_bw.bplan_by, "herunterladen", lambda *_: {"anzahl_quelle": 0, "quellen": {}})  # Stadt Stuttgart
    with pytest.raises(RuntimeError, match="2 von 3"):
        bplan_bw.herunterladen(tmp_path)
    assert not (tmp_path / "arok_bpl.zip").exists()
