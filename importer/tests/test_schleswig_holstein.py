import gzip

import pytest

from grundriss_importer import sh_flurstuecke, wfs

KOPF = b'<wfs:FeatureCollection numberReturned="2" numberMatched="2" xmlns:wfs="http://www.opengis.net/wfs/2.0">'
MEMBER = b"<wfs:member><Flurstueck/></wfs:member>"


def test_vollstaendige_antwort():
    assert sh_flurstuecke.anzahl_pruefen(KOPF + MEMBER * 2 + b"</wfs:FeatureCollection>\n") == 2


@pytest.mark.parametrize("gml", [KOPF + MEMBER + b"</wfs:FeatureCollection>", KOPF + MEMBER * 2, b"<ExceptionReport/>"])
def test_unvollstaendige_antwort(gml):
    with pytest.raises(RuntimeError):
        sh_flurstuecke.anzahl_pruefen(gml)


def test_leere_gemeinde():
    leer = KOPF.replace(b'numberReturned="2"', b'numberReturned="0"')
    assert sh_flurstuecke.anzahl_pruefen(leer.rstrip()[:-1] + b' schemaLocation="x"/>\n') == 0
    with pytest.raises(RuntimeError):
        sh_flurstuecke.anzahl_pruefen(leer)


def test_leere_seite_wird_uebersprungen(tmp_path):
    (tmp_path / "seite_01053105.gml.gz").write_bytes(gzip.compress(KOPF.replace(b'"2"', b'"0"').rstrip()[:-1] + b"/>"))
    assert list(wfs.gml_lesen(tmp_path)) == []
