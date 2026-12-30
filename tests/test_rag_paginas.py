"""F2.5 — visor de página con la cita resaltada.

Los offsets de ``documento_pages`` van sobre el documento entero: pasárselos al
cliente tal cual resalta el trozo equivocado en cuanto la cita no está en la
primera página.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.documentos import TIPO_ACTA, TIPOS_PLIEGO
from services.rag import paginas as mod


def _pagina(documento_id: int, numero: int, texto: str, tipo: str, inicio: int | None) -> Any:
    return {
        "documento_id": documento_id,
        "page_number": numero,
        "texto": texto,
        "start_offset": inicio,
        "end_offset": None if inicio is None else inicio + len(texto),
        "tipo": tipo,
        "filename": f"{documento_id}.pdf",
        "uri": f"https://ejemplo.test/{documento_id}.pdf",
    }


#: Las páginas 1 y 2 del pliego 7 son consecutivas: sin eso no se distinguiría
#: el offset absoluto del relativo.
_FILAS = [
    _pagina(7, 1, "0123456789", "legal", 0),
    _pagina(7, 2, "ABCDEFGHIJ", "legal", 10),
    _pagina(8, 1, "acta p1", TIPO_ACTA, 0),
    _pagina(8, 2, "acta p2", TIPO_ACTA, 7),
    _pagina(9, 1, "otra cosa", "contrato", 0),
    # Extracciones antiguas guardaron páginas sin offset de inicio.
    _pagina(10, 1, "hola mundo", "legal", None),
]


@pytest.fixture(autouse=True)
def _repo_falso(monkeypatch: pytest.MonkeyPatch) -> None:
    """Como el repositorio real: solo las páginas de EXP-1, y sin ``tipos`` solo los pliegos."""

    def _lista(licitacion_id: str, *, tipos: frozenset[str] = TIPOS_PLIEGO, **_kw: Any) -> Any:
        return [f for f in _FILAS if licitacion_id == "EXP-1" and f["tipo"] in tipos]

    monkeypatch.setattr(mod._repo, "list_pages_by_licitacion", _lista)
    # Ninguna licitación de aquí es republicación de otra: su pliego es el suyo.
    monkeypatch.setattr(
        "services.dedupe.expediente_del_pliego", lambda licitacion_id: licitacion_id
    )


def _abrir(documento_id: int = 7, numero: int = 1, **offsets: int) -> Any:
    pagina = mod.get_pagina("EXP-1", documento_id, numero, **offsets)
    assert pagina is not None
    return pagina


def test_devuelve_la_pagina_pedida_con_el_enlace_al_original() -> None:
    pagina = _abrir(7, 2)
    assert (pagina.texto, pagina.page_number, pagina.tipo) == ("ABCDEFGHIJ", 2, "legal")
    assert pagina.uri == "https://ejemplo.test/7.pdf"
    # El total es el del documento, no el de la licitación: se navega dentro del PDF.
    assert pagina.total_paginas == 2
    # Abrir la página no es pedir una cita: no hay omisión que declarar.
    assert (pagina.resaltado_inicio, pagina.resaltado_omitido) == (None, None)


def test_la_version_sustituida_no_enlaza_al_binario_actual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(_FILAS[0], "comprobado_at", "2026-12-01")
    monkeypatch.setitem(_FILAS[0], "retirado_at", "2026-12-02")

    pagina = _abrir()

    assert pagina.uri is None
    assert (pagina.comprobado_at, pagina.retirado_at) == ("2026-12-01", "2026-12-02")


def test_sirve_el_acta_de_la_mesa() -> None:
    """Cada cifra de las puntuaciones enlaza a ella."""
    pagina = _abrir(8, 2)
    assert (pagina.texto, pagina.tipo, pagina.total_paginas) == ("acta p2", TIPO_ACTA, 2)


@pytest.mark.parametrize(
    ("licitacion_id", "documento_id", "numero"),
    [
        pytest.param("EXP-1", 7, 99, id="pagina_inexistente"),
        pytest.param("EXP-1", 1234, 1, id="documento_inexistente"),
        pytest.param("EXP-1", 9, 1, id="otro_tipo_de_documento"),
        # Un `documento_id` de otro expediente no puede leerse desde aquí.
        pytest.param("EXP-DE-OTRO", 7, 1, id="documento_de_otra_licitacion"),
    ],
)
def test_lo_que_no_se_abre(licitacion_id: str, documento_id: int, numero: int) -> None:
    assert mod.get_pagina(licitacion_id, documento_id, numero) is None


@pytest.mark.parametrize(
    ("documento_id", "numero", "inicio", "fin", "resaltado", "citado"),
    [
        (7, 1, 2, 5, (2, 5), "234"),
        # 12-15 del documento es 2-5 de una página que empieza en el 10.
        (7, 2, 12, 15, (2, 5), "CDE"),
        (10, 1, 0, 4, (0, 4), "hola"),
    ],
    ids=["primera_pagina", "absolutos_a_relativos", "pagina_sin_start_offset"],
)
def test_la_cita_se_resalta_en_su_pagina(
    documento_id: int,
    numero: int,
    inicio: int,
    fin: int,
    resaltado: tuple[int, int],
    citado: str,
) -> None:
    pagina = _abrir(documento_id, numero, inicio=inicio, fin=fin)
    assert (pagina.resaltado_inicio, pagina.resaltado_fin) == resaltado
    assert pagina.resaltado_omitido is None
    assert pagina.texto[slice(*resaltado)] == citado


@pytest.mark.parametrize(
    ("offsets", "motivo"),
    [
        ({"inicio": 0, "fin": 999}, mod.MOTIVO_FUERA_DE_RANGO),
        # 12-15 es la página 2; pedirlos sobre la 1 los deja fuera de rango.
        ({"inicio": 12, "fin": 15}, mod.MOTIVO_FUERA_DE_RANGO),
        ({"inicio": 5, "fin": 2}, mod.MOTIVO_INVERTIDOS),
        # Un resaltado de longitud cero no es un resaltado.
        ({"inicio": 3, "fin": 3}, mod.MOTIVO_INVERTIDOS),
        ({"inicio": 3}, mod.MOTIVO_SIN_OFFSETS),
    ],
)
def test_offsets_imposibles_devuelven_la_pagina_entera_y_el_motivo(
    offsets: dict[str, int], motivo: str
) -> None:
    pagina = _abrir(**offsets)
    assert pagina.texto == "0123456789"
    assert (pagina.resaltado_inicio, pagina.resaltado_omitido) == (None, motivo)
