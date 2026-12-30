"""Los ``real`` llegan con todas sus cifras aunque el servidor diga ``extra_float_digits = 0``.

Supabase lo fija así: Postgres manda los float4 en texto con 6 cifras significativas y los
importes adjudicados salían redondeados. Aquí ese valor se pide al abrir la conexión, que
es lo que haría el fichero de configuración del servidor.
"""

from __future__ import annotations

import psycopg
import pytest

from db.connection import _make_pg_configure
from tests.conftest import _pg_test_url


# El pool de lectura va en autocommit y el de escritura no: el `configure` vale en los dos.
@pytest.mark.parametrize("read_only", [False, True])
def test_integration_configure_del_pool_devuelve_el_real_exacto(read_only: bool) -> None:
    def leer() -> object:
        fila = conn.execute("SELECT 11782155::real").fetchone()
        assert fila is not None
        return fila[0]

    with psycopg.connect(
        _pg_test_url(), options="-c extra_float_digits=0", autocommit=read_only
    ) as conn:
        assert leer() == 11782200, "la simulación de Supabase no se aplicó"
        _make_pg_configure(read_only=read_only)(conn)
        assert leer() == 11782155
