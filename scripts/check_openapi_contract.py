"""Gate del contrato API↔web: ninguna operación nueva con respuesta opaca.

El job *Codegen Drift Check* de CI compara el ``api.d.ts`` regenerado contra el
commiteado: verifica que el artefacto está **sincronizado**, no que el contrato
**diga algo**. Una ruta que devuelve ``dict[str, Any]`` pasa ese gate
perfectamente y produce, en el cliente generado::

    content: { "application/json": { [key: string]: unknown } }

…lo que obliga al frontend a reescribir la forma a mano (p. ej.
``interface Renovacion`` en ``renovaciones/page.tsx``). El resultado es
confianza falsa: el tablero está verde sobre un contrato que, para esas
operaciones, no describe nada, y cualquier renombre de campo en el backend
rompe el frontend en runtime sin que mypy ni tsc se enteren.

Este script cierra ese hueco con el mismo patrón que el ratchet TID251 de
``pyproject.toml``: una allowlist explícita que **sólo puede encoger**.

Uso:
    python scripts/check_openapi_contract.py            # falla si hay opacas fuera de la allowlist
    python scripts/check_openapi_contract.py --list     # imprime las opacas actuales
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = _ROOT / "api" / "openapi.json"

# ── RATCHET: operaciones con respuesta 2xx sin schema ────────────────────────
# Para quitar una línea: dale a la ruta un `response_model` (o un tipo de
# retorno Pydantic) y borra su entrada de aquí.
# **Añadir líneas está prohibido.** Una ruta nueva nace tipada.
# 2026-08-03: la allowlist llegó a CERO — las 65 operaciones opacas del
# arranque del ratchet están tipadas. Cualquier operación nueva con
# respuesta opaca falla el check directamente: no se añaden entradas.
ALLOWED_OPAQUE: frozenset[str] = frozenset()

# ── RATCHET: campos opacos dentro de modelos referenciados por `$ref` ───────
# `_is_opaque` se detiene en `$ref`, así que un `dict[str, Any]` dentro de un
# `BaseModel` pasaba desapercibido. `find_opaque_fields` recorre los esquemas
# alcanzables desde respuestas 2xx y congela aquí SOLO los campos legítimamente
# polimórficos o pendientes de vocabulario. **Solo puede encoger.**
ALLOWED_OPAQUE_FIELDS: frozenset[str] = frozenset(
    {
        # Vocabulario de canales pendiente de C2.7 (v130); hoy siempre `None`.
        "FollowItem.channels",
        # JSON libre de métricas ML (`pr_auc`, `f1`, umbrales por clase…) en `model_versions`.
        "ModelActiveVersion.metrics",
        # JSON libre de métricas del histórico de entrenamiento ML (`/feedback/model-info`).
        "ModelHistoryEntry.metrics",
        # JSON libre de métricas del model registry (`/models/*`).
        "ModelVersionOut.metrics",
        # Payload polimórfico por tipo de evento en el ledger de oportunidades (`pursuit_events`).
        "PursuitEventOut.payload",
    }
)


_SUCCESS_CODES = ("200", "201", "202")
_REF_PREFIX = "#/components/schemas/"


#: Tope de recursión. No hay ciclos posibles —un ``$ref`` corta de inmediato—
#: pero un esquema patológicamente anidado no debe colgar el gate de CI.
_MAX_PROFUNDIDAD = 12


def _is_opaque(schema: dict[str, Any], _profundidad: int = 0) -> bool:
    """True si el schema es un objeto sin forma declarada, **a cualquier nivel**.

    ``{"type": "object"}`` a secas es lo que FastAPI emite para
    ``-> dict[str, Any]``: openapi-typescript lo traduce a
    ``{ [key: string]: unknown }``.

    Miraba solo el objeto de primer nivel, y por ahí se colaban las respuestas
    de tipo ``list[dict[str, Any]]``: el esquema de primer nivel es
    ``{"type": "array", ...}``, que no es un objeto, así que pasaba el ratchet
    mientras el cliente TS recibía ``unknown[]`` — exactamente el problema que
    este script existe para impedir. Tres operaciones publicadas vivían en ese
    hueco (``GET /me/keys``, ``GET /models/{name}/versions`` y
    ``GET /webhooks``). Ahora se recorren los ``items`` del array y las ramas
    de las composiciones.

    Los mapas tipados (``dict[str, int]`` → ``additionalProperties: {"type": "integer"}``)
    y las tuplas tipadas (``prefixItems``) no son opacos salvo que su valor o
    algún elemento lo sea.

    Una composición se considera opaca solo si TODAS sus ramas no nulas lo son:
    ``dict[str, Any] | AlgoTipado`` sigue dando al cliente una forma con la que
    trabajar, y marcarla rompería uniones legítimas.
    """
    if _profundidad > _MAX_PROFUNDIDAD:
        return False
    if not schema:
        return True

    # Un `$ref` apunta a un modelo con nombre en `components`: tiene forma por
    # definición, y además corta cualquier posibilidad de ciclo.
    if "$ref" in schema:
        return False

    for clave in ("allOf", "anyOf", "oneOf"):
        ramas = schema.get(clave)
        if isinstance(ramas, list) and ramas:
            no_nulas = [r for r in ramas if isinstance(r, dict) and r.get("type") != "null"]
            if not no_nulas:
                return False
            return all(_is_opaque(r, _profundidad + 1) for r in no_nulas)

    if schema.get("type") == "array":
        prefix_items = schema.get("prefixItems")
        if isinstance(prefix_items, list) and prefix_items:
            return any(
                not isinstance(item, dict) or _is_opaque(item, _profundidad + 1)
                for item in prefix_items
            )
        items = schema.get("items")
        # `items` ausente es `list[Any]`: el cliente recibe `unknown[]` igual.
        if not isinstance(items, dict):
            return True
        return _is_opaque(items, _profundidad + 1)

    if schema.get("type") == "object" and "properties" not in schema:
        additional = schema.get("additionalProperties")
        if isinstance(additional, dict):
            return _is_opaque(additional, _profundidad + 1)
        return additional is not False

    return False


def _nombre_ref(ref: object) -> str | None:
    """Nombre del modelo en ``components.schemas`` si ``ref`` es un ``$ref`` interno."""
    if not isinstance(ref, str) or not ref.startswith(_REF_PREFIX):
        return None
    return ref[len(_REF_PREFIX) :]


def _inspeccionar_propiedades(
    schema: dict[str, Any],
    schemas: dict[str, Any],
    *,
    vistos: frozenset[str],
    inspeccionados: set[str],
    encontrados: set[str],
    prefijo: str | None,
) -> None:
    props = schema.get("properties")
    if not isinstance(props, dict):
        return
    for prop_name, prop_schema in props.items():
        etiqueta = f"{prefijo}.{prop_name}" if prefijo else str(prop_name)
        if not isinstance(prop_schema, dict) or _is_opaque(prop_schema):
            encontrados.add(etiqueta)
        else:
            _recorrer_esquema(
                prop_schema,
                schemas,
                vistos=vistos,
                inspeccionados=inspeccionados,
                encontrados=encontrados,
                prefijo=etiqueta,
            )


def _recorrer_hijos(
    schema: dict[str, Any],
    schemas: dict[str, Any],
    *,
    vistos: frozenset[str],
    inspeccionados: set[str],
    encontrados: set[str],
    prefijo: str | None,
) -> None:
    for clave in ("allOf", "anyOf", "oneOf"):
        ramas = schema.get(clave)
        if isinstance(ramas, list):
            for rama in ramas:
                if isinstance(rama, dict):
                    _recorrer_esquema(
                        rama,
                        schemas,
                        vistos=vistos,
                        inspeccionados=inspeccionados,
                        encontrados=encontrados,
                        prefijo=prefijo,
                    )
    items = schema.get("items")
    if isinstance(items, dict):
        _recorrer_esquema(
            items,
            schemas,
            vistos=vistos,
            inspeccionados=inspeccionados,
            encontrados=encontrados,
            prefijo=prefijo,
        )
    prefix_items = schema.get("prefixItems")
    if isinstance(prefix_items, list):
        for item in prefix_items:
            if isinstance(item, dict):
                _recorrer_esquema(
                    item,
                    schemas,
                    vistos=vistos,
                    inspeccionados=inspeccionados,
                    encontrados=encontrados,
                    prefijo=prefijo,
                )
    additional = schema.get("additionalProperties")
    if isinstance(additional, dict):
        _recorrer_esquema(
            additional,
            schemas,
            vistos=vistos,
            inspeccionados=inspeccionados,
            encontrados=encontrados,
            prefijo=prefijo,
        )


def _recorrer_esquema(
    schema: dict[str, Any],
    schemas: dict[str, Any],
    *,
    vistos: frozenset[str],
    inspeccionados: set[str],
    encontrados: set[str],
    prefijo: str | None = None,
) -> None:
    """Resuelve ``$ref`` con detección de ciclos (``vistos``) y anota campos opacos."""
    nombre = _nombre_ref(schema.get("$ref"))
    if nombre is not None:
        if nombre in vistos or nombre in inspeccionados:
            return
        objetivo = schemas.get(nombre)
        if not isinstance(objetivo, dict):
            return
        inspeccionados.add(nombre)
        siguiente = vistos | {nombre}
        _inspeccionar_propiedades(
            objetivo,
            schemas,
            vistos=siguiente,
            inspeccionados=inspeccionados,
            encontrados=encontrados,
            prefijo=nombre,
        )
        _recorrer_hijos(
            objetivo,
            schemas,
            vistos=siguiente,
            inspeccionados=inspeccionados,
            encontrados=encontrados,
            prefijo=nombre,
        )
        return

    _inspeccionar_propiedades(
        schema,
        schemas,
        vistos=vistos,
        inspeccionados=inspeccionados,
        encontrados=encontrados,
        prefijo=prefijo,
    )
    _recorrer_hijos(
        schema,
        schemas,
        vistos=vistos,
        inspeccionados=inspeccionados,
        encontrados=encontrados,
        prefijo=prefijo,
    )


def _iter_2xx_schemas(spec: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Pares ``("METHOD /path", schema)`` de las respuestas 2xx JSON del spec."""
    salidas: list[tuple[str, dict[str, Any]]] = []
    for path, operations in spec.get("paths", {}).items():
        if not isinstance(operations, dict):
            continue
        for method, op in operations.items():
            if not isinstance(op, dict) or "responses" not in op:
                continue
            response = next(
                (op["responses"][c] for c in _SUCCESS_CODES if c in op["responses"]), None
            )
            if not isinstance(response, dict):
                continue
            content = (response.get("content") or {}).get("application/json")
            if not isinstance(content, dict):
                continue
            schema = content.get("schema")
            salidas.append((f"{method.upper()} {path}", schema if isinstance(schema, dict) else {}))
    return salidas


def find_opaque(spec: dict[str, Any]) -> list[str]:
    """Devuelve ``"METHOD /path"`` de cada operación con respuesta 2xx opaca."""
    return sorted(op for op, schema in _iter_2xx_schemas(spec) if _is_opaque(schema))


def find_opaque_fields(spec: dict[str, Any]) -> list[str]:
    """Devuelve ``"Modelo.campo"`` de toda propiedad opaca en modelos 2xx (resolviendo ``$ref``)."""
    schemas = (spec.get("components") or {}).get("schemas") or {}
    if not isinstance(schemas, dict):
        schemas = {}
    encontrados: set[str] = set()
    inspeccionados: set[str] = set()
    for op, schema in _iter_2xx_schemas(spec):
        _recorrer_esquema(
            schema,
            schemas,
            vistos=frozenset(),
            inspeccionados=inspeccionados,
            encontrados=encontrados,
            prefijo=op,
        )
    return sorted(encontrados)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="Imprime las opacas y sale")
    parser.add_argument("--spec", type=Path, default=_SPEC)
    args = parser.parse_args()

    if not args.spec.exists():
        print(f"[ERROR] No existe {args.spec}. Ejecutá `make openapi` primero.")
        sys.exit(2)

    # `encoding="utf-8"` explícito: sin él Python usa la codificación de la
    # plataforma, que en Windows es cp1252, y el fichero revienta con
    # UnicodeDecodeError en cuanto un summary lleva una tilde — o sea siempre,
    # porque la API está documentada en castellano. El gate era inejecutable
    # fuera de Linux y el fallo no decía nada de codificaciones: decía
    # "character maps to <undefined>" a mitad de un byte.
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    opaque = find_opaque(spec)
    opaque_fields = find_opaque_fields(spec)

    if args.list:
        for entry in opaque:
            print(entry)
        for field in opaque_fields:
            print(f"field: {field}")
        sys.exit(0)

    nuevas = sorted(set(opaque) - ALLOWED_OPAQUE)
    resueltas = sorted(ALLOWED_OPAQUE - set(opaque))
    campos_nuevos = sorted(set(opaque_fields) - ALLOWED_OPAQUE_FIELDS)
    campos_resueltos = sorted(ALLOWED_OPAQUE_FIELDS - set(opaque_fields))

    print()
    print("─── Contrato API↔web: respuestas y campos opacos ($ref) ───────")
    print(f"  Operaciones opacas : {len(opaque)} (allowlist: {len(ALLOWED_OPAQUE)})")
    print(f"  Campos opacos $ref : {len(opaque_fields)} (allowlist: {len(ALLOWED_OPAQUE_FIELDS)})")

    fallo = False

    if resueltas:
        print(f"\n[ACCIÓN] {len(resueltas)} operación(es) ya tipada(s) siguen en la allowlist.")
        print("Borralas de ALLOWED_OPAQUE — el ratchet sólo puede encoger:")
        for entry in resueltas:
            print(f"    {entry}")
        fallo = True

    if nuevas:
        print(f"\n[FAIL] {len(nuevas)} operación(es) nueva(s) con respuesta opaca:")
        for entry in nuevas:
            print(f"    {entry}")
        print(
            "\nUna ruta nueva nace tipada: declará un `response_model` (o un tipo de\n"
            "retorno Pydantic) en vez de `dict[str, Any]`. Añadir entradas a\n"
            "ALLOWED_OPAQUE está prohibido."
        )
        fallo = True

    if campos_resueltos:
        print(f"\n[ACCIÓN] {len(campos_resueltos)} campo(s) ya tipado(s) siguen en la allowlist.")
        print("Borralos de ALLOWED_OPAQUE_FIELDS — el ratchet sólo puede encoger:")
        for field in campos_resueltos:
            print(f"    {field}")
        fallo = True

    if campos_nuevos:
        print(f"\n[FAIL] {len(campos_nuevos)} campo(s) nuevo(s) opaco(s) dentro de modelos $ref:")
        for field in campos_nuevos:
            print(f"    {field}")
        print(
            "\nUn campo nuevo nace tipado: declará un sub-modelo Pydantic o un mapa\n"
            "con valor tipado (`dict[str, int]`, etc.) en vez de `dict[str, Any]`."
        )
        fallo = True

    if fallo:
        sys.exit(1)

    print("\n[OK] Sin operaciones ni campos opacos fuera de la allowlist. ✅")
    sys.exit(0)


if __name__ == "__main__":
    main()
