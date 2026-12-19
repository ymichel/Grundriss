import pytest

from grundriss_importer import sh_flurstuecke

KOPF = b'<wfs:FeatureCollection numberReturned="2" numberMatched="2" xmlns:wfs="http://www.opengis.net/wfs/2.0">'
MEMBER = b"<wfs:member><Flurstueck/></wfs:member>"


def test_vollstaendige_antwort():
    assert sh_flurstuecke.anzahl_pruefen(KOPF + MEMBER * 2 + b"</wfs:FeatureCollection>\n") == 2


@pytest.mark.parametrize("gml", [KOPF + MEMBER + b"</wfs:FeatureCollection>", KOPF + MEMBER * 2, b"<ExceptionReport/>"])
def test_unvollstaendige_antwort(gml):
    with pytest.raises(RuntimeError):
        sh_flurstuecke.anzahl_pruefen(gml)
