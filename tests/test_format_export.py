"""El resto de casos de ``shared.geo`` está en ``tests/test_shared_geo.py``."""

from shared.geo import nuts_to_ccaa


def test_un_nuts_espanol_desconocido_no_resuelve_ninguna_ccaa():
    assert nuts_to_ccaa("ES999") is None
