"""Búsqueda global de la paleta y socios de UTE.

Las dos comparten la regla de no rellenar: la paleta declara qué tipos buscó y el
buscador de socios devuelve lista vacía con motivo en vez de las empresas más
grandes del corpus.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from services.busqueda_global import MIN_LONGITUD, buscar_global, es_nif
from services.competitive.socios import MIN_CONTRATOS, sugerir_socios

# ── Búsqueda global ─────────────────────────────────────────────────────────


class _RepoFalso:
    """Repositorio de búsqueda en memoria. Una respuesta que es una excepción, se lanza."""

    def __init__(self, **respuestas: Any) -> None:
        self._r = respuestas
        self.llamadas: list[str] = []

    def _responder(self, tipo: str) -> list[dict[str, Any]]:
        self.llamadas.append(tipo)
        respuesta = self._r.get(tipo, [])
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    def expedientes(self, termino: str, limite: int) -> list[dict[str, Any]]:
        return self._responder("expedientes")

    def empresas(self, termino: str, limite: int) -> list[dict[str, Any]]:
        return self._responder("empresas")

    def organos(self, termino: str, limite: int) -> list[dict[str, Any]]:
        return self._responder("organos")

    def oportunidades(self, termino: str, org: int, limite: int) -> list[dict[str, Any]]:
        return self._responder("oportunidades")

    def empresa_por_nif(self, nif: str) -> dict[str, Any] | None:
        return self._r.get("nif")


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Inyecta el repositorio falso en el import diferido del servicio."""

    def _instalar(**respuestas: Any) -> _RepoFalso:
        falso = _RepoFalso(**respuestas)
        monkeypatch.setattr("db.repositories.busqueda.BusquedaRepository", lambda: falso)
        return falso

    return _instalar


@pytest.mark.parametrize("q", ["", " ", "ab", "  a "])
def test_un_termino_corto_no_busca_y_lo_dice(q: str) -> None:
    """200 con motivo, no 422: la paleta consulta en cada tecla."""
    respuesta = buscar_global(q)
    assert respuesta.resultados == []
    assert str(MIN_LONGITUD) in (respuesta.sin_busqueda or "")


@pytest.mark.parametrize(
    ("organization_id", "oportunidades"), [(None, []), (7, ["oportunidad"])], ids=["sin", "con"]
)
def test_las_oportunidades_solo_se_buscan_con_organizacion(
    repo: Any, organization_id: int | None, oportunidades: list[str]
) -> None:
    """«No busqué» y «no encontré» son respuestas distintas."""
    falso = repo()
    respuesta = buscar_global("ejemplo", organization_id=organization_id)
    assert respuesta.tipos_buscados == ["expediente", "empresa", "organo", *oportunidades]
    assert ("oportunidades" in falso.llamadas) is bool(oportunidades)


def test_los_resultados_se_cuentan_por_tipo_y_no_dejan_huecos(repo: Any) -> None:
    repo(
        expedientes=[{"id": "EXP-1", "titulo": None, "subtitulo": None}],
        empresas=[{"id": 5, "titulo": "Empresa Ejemplo", "subtitulo": ""}],
    )
    respuesta = buscar_global("ejemplo")

    assert respuesta.por_tipo == {"expediente": 1, "empresa": 1}
    # El id viaja siempre como texto; sin título se usa el id; el subtítulo vacío es nulo.
    assert [(r.id, r.titulo, r.subtitulo, r.exacto) for r in respuesta.resultados] == [
        ("EXP-1", "EXP-1", None, False),
        ("5", "Empresa Ejemplo", None, False),
    ]


def test_un_expediente_dice_su_estado_su_plazo_y_su_importe(repo: Any) -> None:
    comun = {"titulo": "Soporte", "subtitulo": None, "estado": "PUB", "fecha_limite": "2099-01-15"}
    repo(
        expedientes=[{"id": "E1", **comun, "importe": 9_000.0}, {"id": "E2", **comun, "importe": 0}]
    )

    con_importe, sin_importe = buscar_global("soporte").resultados

    assert (con_importe.estado, con_importe.fecha_limite, con_importe.importe) == (
        "PUB",
        "2099-01-15",
        9_000.0,
    )
    # Un 0 en la fuente es «no informado».
    assert sin_importe.importe is None


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("Z9999999R", True),
        ("X1111111P", True),
        ("12345678Z", True),
        ("indra", False),
        ("A2859903", False),
        ("Z99999999R", False),
        ("", False),
    ],
)
def test_reconoce_un_nif(valor: str, esperado: bool) -> None:
    assert es_nif(valor) is esperado


def test_el_nif_exacto_encabeza_y_se_marca(repo: Any) -> None:
    """Quien teclea un NIF no busca: identifica. La paleta abre el perfil."""
    repo(nif={"id": 5, "nombre_canonico": "Empresa Ejemplo", "nif": "Z9999999R"})
    primero = buscar_global("Z9999999R").resultados[0]
    assert (primero.exacto, primero.tipo) == (True, "empresa")


def test_un_tipo_caido_no_tumba_los_demas(repo: Any) -> None:
    """Un fallo parcial visto como «no hay nada» es el peor resultado."""
    repo(
        expedientes=RuntimeError("tabla caída"),
        empresas=[{"id": 5, "titulo": "Empresa Ejemplo", "subtitulo": None}],
    )
    respuesta = buscar_global("ejemplo")
    assert respuesta.por_tipo == {"empresa": 1}
    # El tipo caído sigue declarado como buscado: se intentó.
    assert "expediente" in respuesta.tipos_buscados


# ── Socios de UTE ───────────────────────────────────────────────────────────


def _adjudicaciones(filas: list[dict[str, Any]]) -> pd.DataFrame:
    base = {
        "id": 0,
        "titulo": "Servicios SAP",
        "cpv": "72220000",
        "ccaa": "Madrid",
        "importe_adjudicado": 100_000.0,
        "empresa_key": "acme",
        "nombre_canonico": "ACME",
        "organo_contratacion": "Ayto A",
        "es_ute": 0,
        "es_pyme": 0,
    }
    return pd.DataFrame([{**base, **fila} for fila in filas])


def test_sin_adjudicaciones_lo_declara() -> None:
    resultado = sugerir_socios(pd.DataFrame())
    assert resultado.sin_resultados is not None
    assert resultado.lideres == []


def test_por_debajo_del_minimo_no_propone() -> None:
    """Con dos contratos, la «especialización» es una casualidad."""
    resultado = sugerir_socios(_adjudicaciones([{"id": i} for i in range(MIN_CONTRATOS - 1)]))
    assert resultado.socios == []
    assert str(MIN_CONTRATOS) in (resultado.sin_resultados or "")


@pytest.mark.parametrize(
    ("campos", "motivo"),
    [
        (lambda i: {"organo_contratacion": f"Ayto {i}"}, "5 órganos"),
        (lambda _i: {"es_ute": 1}, "UTE"),
        (lambda _i: {"es_pyme": 1}, "PYME"),
        # Sin nada que la distinga, el motivo es el volumen: un hecho medido.
        (lambda _i: {}, "5 adjudicaciones"),
    ],
    ids=["muchos-organos", "ute", "pyme", "de-reserva"],
)
def test_toda_sugerencia_lleva_su_motivo(campos: Any, motivo: str) -> None:
    resultado = sugerir_socios(_adjudicaciones([{"id": i, **campos(i)} for i in range(5)]))
    assert resultado.n_adjudicaciones == 5
    assert motivo in " ".join(resultado.socios[0].motivos)


def test_excluir_no_promociona_a_quien_no_llegaba() -> None:
    """El corte por mínimo se hace sobre el universo real."""
    filas = [{"id": i} for i in range(5)]
    filas += [{"id": 100, "empresa_key": "pequena", "nombre_canonico": "Pequeña"}]
    assert sugerir_socios(_adjudicaciones(filas), excluir={"acme"}).socios == []


def test_respeta_el_limite() -> None:
    filas = [
        {"id": i, "empresa_key": f"e{i % 4}", "nombre_canonico": f"E{i % 4}"} for i in range(40)
    ]
    assert len(sugerir_socios(_adjudicaciones(filas), limit=2).socios) == 2


def test_lideres_y_muestra_son_los_del_cpv_pedido() -> None:
    """Con ``cpv``, ni el líder ni el tamaño de muestra salen de otro CPV."""
    ajena = {
        "cpv": "48000000",
        "empresa_key": "ajena",
        "nombre_canonico": "Ajena",
        "importe_adjudicado": 9_000_000.0,
    }
    filas = [{"id": i} for i in range(4)] + [{"id": 100 + i, **ajena} for i in range(6)]

    resultado = sugerir_socios(_adjudicaciones(filas), cpv="72")

    assert resultado.n_adjudicaciones == 4
    assert [lider.empresa_key for lider in resultado.lideres] == ["acme"]
    assert resultado.lideres[0].cuota_pct == 100.0
