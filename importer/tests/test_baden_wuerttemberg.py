import io
import zipfile

import pytest

from grundriss_importer import bw_opendata, lod2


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
