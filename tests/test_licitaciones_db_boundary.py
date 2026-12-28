"""La conexión del retrieval híbrido se abre en ``db/``, no en quien lo llama."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from db.search_backend import hybrid_search_docs


def test_abre_connect_read_y_pasa_la_conexion_al_backend():
    cm = MagicMock()
    with (
        patch("db.database.connect_read", return_value=cm) as abrir,
        patch("db.search_backend.PgTsBackend") as backend,
    ):
        backend.return_value.hybrid_search_docs.return_value = [{"id_externo": "Y"}]
        docs = hybrid_search_docs("q", [0.1, 0.2], ccaa="Madrid", limit=7)

    abrir.assert_called_once_with()
    assert docs == [{"id_externo": "Y"}]
    args, kwargs = backend.return_value.hybrid_search_docs.call_args
    assert args == (cm.__enter__.return_value, "q", [0.1, 0.2])
    assert (kwargs["ccaa"], kwargs["tecnologia"], kwargs["limit"]) == ("Madrid", None, 7)
