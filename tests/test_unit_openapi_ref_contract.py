"""``scripts/check_openapi_contract.py``: campos opacos a través de ``$ref`` y ciclos."""

from __future__ import annotations

import json
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

contrato: Any = import_module("scripts.check_openapi_contract")

_OPACO = {"type": "object", "additionalProperties": True}
_NULO = {"type": "null"}


def _ref(nombre: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{nombre}"}


def _objeto(**propiedades: Any) -> dict[str, Any]:
    return {"type": "object", "properties": propiedades}


def _lista(items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": items}


def _mapa(valores: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": valores}


def _json(esquema: dict[str, Any]) -> dict[str, Any]:
    return {"content": {"application/json": {"schema": esquema}}}


def _spec(raiz: str, **esquemas: Any) -> dict[str, Any]:
    """Un GET cuyo 200 devuelve el esquema ``raiz``."""
    return {
        "paths": {"/api/v1/recurso": {"get": {"responses": {"200": _json(_ref(raiz))}}}},
        "components": {"schemas": esquemas},
    }


def test_detecta_campos_opacos_dentro_de_ref_y_anidados() -> None:
    spec = _spec(
        "Raiz",
        Raiz=_objeto(
            ok={"type": "string"},
            crudo=_OPACO,
            opcional_crudo={"anyOf": [_OPACO, _NULO]},
            lista_opaca=_lista({"type": "object"}),
            mapa_opaco=_mapa(_OPACO),
            hijos=_lista(_ref("Hijo")),
            por_clave=_mapa(_ref("MapaValor")),
        ),
        Hijo=_objeto(nombre={"type": "string"}, payload={"type": "object"}),
        MapaValor=_objeto(extra={"anyOf": [{"type": "object"}, _NULO]}),
    )
    assert contrato.find_opaque(spec) == []
    assert contrato.find_opaque_fields(spec) == [
        "Hijo.payload",
        "MapaValor.extra",
        "Raiz.crudo",
        "Raiz.lista_opaca",
        "Raiz.mapa_opaco",
        "Raiz.opcional_crudo",
    ]


def test_no_marca_mapas_ni_tuplas_tipadas_como_opacas() -> None:
    numero = {"type": "number"}
    tupla = {"type": "array", "prefixItems": [numero, numero], "minItems": 2, "maxItems": 2}
    spec = _spec(
        "Metricas",
        Metricas=_objeto(
            por_tipo=_mapa({"type": "integer"}),
            intervalo=tupla,
            etiquetas=_mapa(_lista(_ref("Etiqueta"))),
        ),
        Etiqueta=_objeto(slug={"type": "string"}),
    )
    assert contrato.find_opaque_fields(spec) == []


def test_resuelve_ciclos_directos_y_mutuos_sin_bucle_infinito() -> None:
    spec = _spec(
        "Nodo",
        Nodo=_objeto(padre={"anyOf": [_ref("Nodo"), _NULO]}, par=_ref("CicloA"), meta_nodo=_OPACO),
        CicloA=_objeto(b=_ref("CicloB")),
        CicloB=_objeto(a=_ref("CicloA"), raw={"type": "object"}),
    )
    assert contrato.find_opaque_fields(spec) == ["CicloB.raw", "Nodo.meta_nodo"]


def test_ignora_esquemas_no_alcanzables_desde_respuestas_2xx() -> None:
    operacion = {
        "requestBody": _json(_ref("SoloEntrada")),
        "responses": {"201": _json(_ref("Salida")), "422": _json(_ref("SoloError"))},
    }
    opaco = _objeto(datos={"type": "object"})
    spec = {
        "paths": {"/api/v1/recurso": {"post": operacion}},
        "components": {
            "schemas": {
                "Salida": _objeto(id={"type": "integer"}),
                "SoloEntrada": opaco,
                "SoloError": opaco,
                "Huerfano": opaco,
            }
        },
    }
    assert contrato.find_opaque_fields(spec) == []


@pytest.mark.parametrize(
    ("campos", "salida"),
    [
        pytest.param({"legacy": {"type": "object"}}, 0, id="lo-congelado"),
        pytest.param({"legacy": {"type": "object"}, "nuevo": _OPACO}, 1, id="opaco-nuevo"),
        pytest.param({"legacy": {"type": "string"}}, 1, id="fosil-ya-tipado"),
    ],
)
def test_el_ratchet_falla_en_campo_nuevo_y_en_fosil(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, campos: dict[str, Any], salida: int
) -> None:
    monkeypatch.setattr(contrato, "ALLOWED_OPAQUE", frozenset())
    monkeypatch.setattr(contrato, "ALLOWED_OPAQUE_FIELDS", frozenset({"Modelo.legacy"}))
    archivo = tmp_path / "openapi.json"
    archivo.write_text(json.dumps(_spec("Modelo", Modelo=_objeto(**campos))), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["check_openapi_contract.py", "--spec", str(archivo)])
    with pytest.raises(SystemExit) as exc:
        contrato.main()
    assert exc.value.code == salida
