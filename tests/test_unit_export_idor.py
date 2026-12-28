"""Aislamiento entre usuarios en la superficie de exports (issue #50).

El fallo original era un almacén de trabajos en memoria con ids adivinables. Se
retiró con los endpoints asíncronos
(``docs/rfc/2026-09-03-rfc-retirada-exports-asincronos.md``); el invariante —nadie
se descarga la exportación de otro— se fija aquí sobre el diseño síncrono.
"""

from __future__ import annotations

import inspect

import pytest

import api.routes.exports as exports_mod

_FIRMA = inspect.signature(exports_mod.download_export).parameters


def test_no_hay_almacen_de_trabajos_compartido() -> None:
    """Un contenedor mutable de módulo que sobrevive a la petición es la forma de #50.

    Las constantes en MAYÚSCULAS se excluyen: son configuración, no estado.
    """
    estado = [
        nombre
        for nombre, valor in vars(exports_mod).items()
        if isinstance(valor, (dict, list, set))
        and not nombre.startswith("__")
        and not nombre.isupper()
    ]
    assert not estado, (
        f"api/routes/exports.py acumula estado entre peticiones: {sorted(estado)}. "
        "Si hace falta estado compartido va a Redis con clave por usuario, no a un contenedor "
        "de módulo — ver el RFC de retirada de exports asíncronos."
    )


@pytest.mark.parametrize(
    "nombre", ["create_export", "get_export", "delete_export", "download_export_job"]
)
def test_los_endpoints_asincronos_siguen_retirados(nombre: str) -> None:
    """Si la máquina 202+poll vuelve, que sea con backend compartido entre instancias."""
    assert not hasattr(exports_mod, nombre)


def test_la_descarga_sincrona_no_acepta_identificador_ajeno() -> None:
    """Se parametriza por filtros: nada de «dame el resultado con este id»."""
    assert not {"job_id", "export_id", "owner", "user_id"} & set(_FIRMA)


def test_la_descarga_sincrona_exige_autenticacion() -> None:
    assert any("require_" in repr(p.default) for p in _FIRMA.values()), (
        "download_export ya no exige autenticación: cualquiera se lleva el corpus filtrado."
    )


def test_la_firma_del_calendario_es_por_usuario_y_no_transferible() -> None:
    """La URL firmada del calendario es la única entrada a este módulo sin sesión."""
    token_a = exports_mod._firma_calendario(1)
    token_b = exports_mod._firma_calendario(2)

    assert token_a != token_b, "dos usuarios distintos obtienen la misma firma"
    assert exports_mod._verificar_firma_calendario(1, token_a)
    assert exports_mod._verificar_firma_calendario(2, token_b)

    assert not exports_mod._verificar_firma_calendario(2, token_a), (
        "la firma del usuario 1 abre el calendario del usuario 2 (IDOR)"
    )
    assert not exports_mod._verificar_firma_calendario(1, token_b)
    assert not exports_mod._verificar_firma_calendario(1, "invalido")
    assert not exports_mod._verificar_firma_calendario(1, "")
