"""Tests unitarios de ``scripts/check_openapi_contract.py`` sobre ``$ref`` y ciclos.

Verifica el cierre del hueco donde ``_is_opaque`` se detenía en ``$ref`` y dejaba
pasar ``dict[str, Any]`` dentro de modelos Pydantic:

- detección de campos opacos directos y anidados a través de ``$ref``, arrays,
  uniones (``anyOf``) y mapas tipados (``additionalProperties``);
- los mapas tipados (``dict[str, int]``) y tuplas tipadas (``prefixItems``) no
  dan falso positivo;
- la resolución de ``$ref`` termina ante ciclos directos (``Nodo -> Nodo``) y
  mutuos (``A -> B -> A``), sin dejar de reportar los campos opacos del ciclo;
- los esquemas no alcanzables desde respuestas 2xx (p. ej. sólo en 422 o
  huérfanos) no se reportan;
- el ratchet ``ALLOWED_OPAQUE_FIELDS`` falla tanto ante campos opacos nuevos
  como ante fósiles ya tipados.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _cargar_contrato() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_openapi_contract", _REPO_ROOT / "scripts" / "check_openapi_contract.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _spec_con_2xx(schema_respuesta: dict[str, Any], schemas: dict[str, Any]) -> dict[str, Any]:
    return {
        "paths": {
            "/api/v1/recurso": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {"application/json": {"schema": schema_respuesta}},
                        }
                    }
                }
            }
        },
        "components": {"schemas": schemas},
    }


def test_detecta_campos_opacos_dentro_de_ref_y_anidados() -> None:
    contrato = _cargar_contrato()
    spec = _spec_con_2xx(
        {"$ref": "#/components/schemas/Raiz"},
        {
            "Raiz": {
                "type": "object",
                "properties": {
                    "ok": {"type": "string"},
                    "crudo": {"type": "object", "additionalProperties": True},
                    "opcional_crudo": {
                        "anyOf": [
                            {"type": "object", "additionalProperties": True},
                            {"type": "null"},
                        ]
                    },
                    "lista_opaca": {
                        "type": "array",
                        "items": {"type": "object"},
                    },
                    "mapa_opaco": {
                        "type": "object",
                        "additionalProperties": {"type": "object", "additionalProperties": True},
                    },
                    "hijos": {
                        "type": "array",
                        "items": {"$ref": "#/components/schemas/Hijo"},
                    },
                    "por_clave": {
                        "type": "object",
                        "additionalProperties": {"$ref": "#/components/schemas/MapaValor"},
                    },
                },
            },
            "Hijo": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "payload": {"type": "object"},
                },
            },
            "MapaValor": {
                "type": "object",
                "properties": {
                    "extra": {"anyOf": [{"type": "object"}, {"type": "null"}]},
                },
            },
        },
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
    contrato = _cargar_contrato()
    spec = _spec_con_2xx(
        {"$ref": "#/components/schemas/Metricas"},
        {
            "Metricas": {
                "type": "object",
                "properties": {
                    "por_tipo": {"type": "object", "additionalProperties": {"type": "integer"}},
                    "intervalo": {
                        "type": "array",
                        "prefixItems": [{"type": "number"}, {"type": "number"}],
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "etiquetas": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/Etiqueta"},
                        },
                    },
                },
            },
            "Etiqueta": {
                "type": "object",
                "properties": {"slug": {"type": "string"}},
            },
        },
    )

    assert contrato.find_opaque_fields(spec) == []


def test_resuelve_ciclos_directos_y_mutuos_sin_bucle_infinito() -> None:
    contrato = _cargar_contrato()
    spec = _spec_con_2xx(
        {"$ref": "#/components/schemas/Nodo"},
        {
            "Nodo": {
                "type": "object",
                "properties": {
                    "padre": {
                        "anyOf": [{"$ref": "#/components/schemas/Nodo"}, {"type": "null"}],
                    },
                    "par": {"$ref": "#/components/schemas/CicloA"},
                    "meta_nodo": {"type": "object", "additionalProperties": True},
                },
            },
            "CicloA": {
                "type": "object",
                "properties": {
                    "b": {"$ref": "#/components/schemas/CicloB"},
                },
            },
            "CicloB": {
                "type": "object",
                "properties": {
                    "a": {"$ref": "#/components/schemas/CicloA"},
                    "raw": {"type": "object"},
                },
            },
        },
    )

    assert contrato.find_opaque_fields(spec) == ["CicloB.raw", "Nodo.meta_nodo"]


def test_ignora_esquemas_no_alcanzables_desde_respuestas_2xx() -> None:
    contrato = _cargar_contrato()
    spec = {
        "paths": {
            "/api/v1/recurso": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/SoloEntrada"}
                            }
                        }
                    },
                    "responses": {
                        "201": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/SalidaTipada"}
                                }
                            }
                        },
                        "422": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/SoloError"}
                                }
                            }
                        },
                    },
                }
            }
        },
        "components": {
            "schemas": {
                "SalidaTipada": {"type": "object", "properties": {"id": {"type": "integer"}}},
                "SoloEntrada": {"type": "object", "properties": {"datos": {"type": "object"}}},
                "SoloError": {"type": "object", "properties": {"detalle": {"type": "object"}}},
                "Huerfano": {"type": "object", "properties": {"raw": {"type": "object"}}},
            }
        },
    }

    assert contrato.find_opaque_fields(spec) == []


def test_cli_ratchet_falla_en_campo_nuevo_y_en_fosil(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    contrato = _cargar_contrato()
    monkeypatch.setattr(contrato, "ALLOWED_OPAQUE", frozenset())
    monkeypatch.setattr(contrato, "ALLOWED_OPAQUE_FIELDS", frozenset({"Modelo.legacy"}))

    def _ejecutar(spec: dict[str, Any]) -> int:
        archivo = tmp_path / "openapi.json"
        archivo.write_text(json.dumps(spec), encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["check_openapi_contract.py", "--spec", str(archivo)])
        with pytest.raises(SystemExit) as exc:
            contrato.main()
        assert isinstance(exc.value.code, int)
        return exc.value.code

    # Exactamente lo congelado → verde.
    spec_ok = _spec_con_2xx(
        {"$ref": "#/components/schemas/Modelo"},
        {"Modelo": {"type": "object", "properties": {"legacy": {"type": "object"}}}},
    )
    assert _ejecutar(spec_ok) == 0

    # Campo opaco nuevo fuera de la allowlist → falla.
    spec_nuevo = _spec_con_2xx(
        {"$ref": "#/components/schemas/Modelo"},
        {
            "Modelo": {
                "type": "object",
                "properties": {
                    "legacy": {"type": "object"},
                    "nuevo": {"type": "object", "additionalProperties": True},
                },
            }
        },
    )
    assert _ejecutar(spec_nuevo) == 1

    # Fósil (el campo de la allowlist ya se tipó) → falla para obligar a encogerla.
    spec_fosil = _spec_con_2xx(
        {"$ref": "#/components/schemas/Modelo"},
        {"Modelo": {"type": "object", "properties": {"legacy": {"type": "string"}}}},
    )
    assert _ejecutar(spec_fosil) == 1
