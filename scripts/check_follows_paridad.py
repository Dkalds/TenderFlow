#!/usr/bin/env python3
"""Mide la paridad entre ``follows`` y las tres tablas que lo alimentan (ADR-031 §B).

Por qué existe
--------------
ADR-031 pone una condición explícita antes de mover una sola lectura a
``follows``: reproducir, **para cada usuario**, favoritos + empresas +
descartes desde la tabla unificada con **cero diferencias**, medido contra
producción. Sin ese número, retirar los endpoints antiguos no es una migración
sino una apuesta con el dato del cliente.

Este script es ese número. No repara nada y no escribe: sólo cuenta y dice qué
falta y qué sobra.

Qué compara
-----------
Tres pares, cada uno con la proyección que el backfill de v130 declaró:

* ``watchlist_items``    → ``(user_key, 'licitacion', id_externo, 'seguir')``
* ``watchlist_empresas`` → ``(user_key, 'empresa', empresa_id::text, 'seguir')``
* ``radar_dismissals``   → ``(user_key, 'licitacion', id_externo, 'descartar')``

Con su ámbito (organización y visibilidad, o caducidad en los descartes), porque las
lecturas filtran por él: un favorito guardado en otra organización tampoco se vería.

Y devuelve, por par:

- ``faltan``  — está en la tabla de origen y no en ``follows``. **Es el que
  bloquea la migración:** cada fila aquí es un favorito que el usuario perdería
  el día que la lectura cambie de sitio.
- ``sobran``  — está en ``follows`` y no en el origen. En los descartes bloquea
  igual: escondería en el Radar una licitación que el usuario ya restauró. En
  favoritos y empresas no: es algo de más a la vista, casi siempre un borrado
  que no se propagó o un seguimiento creado por ``POST /follows``.
- ``usuarios_con_diferencias`` — porque «12 filas» no dice si es un usuario
  raro o el sistema entero.

Uso::

    python scripts/check_follows_paridad.py            # texto, exit 1 si algo bloquea
    python scripts/check_follows_paridad.py --json     # para un job
    python scripts/check_follows_paridad.py --detalle 20

Exit 0 sólo si no bloquea ninguna fila en los tres pares.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Diferencia:
    """Resultado de comparar una tabla de origen con ``follows``."""

    tabla: str
    target_type: str
    kind: str
    filas_origen: int = 0
    filas_follows: int = 0
    faltan: int = 0
    sobran: int = 0
    usuarios_con_diferencias: int = 0
    ejemplos_faltan: list[str] = field(default_factory=list)
    ejemplos_sobran: list[str] = field(default_factory=list)

    @property
    def bloquean(self) -> int:
        """Las que falten y, en los descartes, también las que sobren. Ver la cabecera."""
        return self.faltan + (self.sobran if self.kind == "descartar" else 0)

    @property
    def ok(self) -> bool:
        return self.bloquean == 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "tabla": self.tabla,
            "target_type": self.target_type,
            "kind": self.kind,
            "filas_origen": self.filas_origen,
            "filas_follows": self.filas_follows,
            "faltan": self.faltan,
            "sobran": self.sobran,
            "usuarios_con_diferencias": self.usuarios_con_diferencias,
            "ejemplos_faltan": self.ejemplos_faltan,
            "ejemplos_sobran": self.ejemplos_sobran,
            "ok": self.ok,
        }


def medir(detalle: int = 5) -> list[Diferencia]:
    """Los tres pares, en el orden de ``PARES_DE_ORIGEN``.

    El SQL está en ``db/repositories/follows.py``: en ``scripts/`` está
    prohibido (ADR-022, y el ratchet TID251 lo verifica). Aquí sólo se le da
    forma al resultado.
    """
    from db.repositories.follows import PARES_DE_ORIGEN, paridad_con_origen

    salida: list[Diferencia] = []
    for tabla, expr, target_type, kind in PARES_DE_ORIGEN:
        crudo = paridad_con_origen(tabla, expr, target_type, kind)
        faltan = crudo["faltan"]
        sobran = crudo["sobran"]
        salida.append(
            Diferencia(
                tabla=tabla,
                target_type=target_type,
                kind=kind,
                filas_origen=int(crudo["filas_origen"]),
                filas_follows=int(crudo["filas_follows"]),
                faltan=len(faltan),
                sobran=len(sobran),
                usuarios_con_diferencias=len({u for u, _ in faltan} | {u for u, _ in sobran}),
                ejemplos_faltan=[f"{u}\u2192{t}" for u, t in faltan[:detalle]],
                ejemplos_sobran=[f"{u}\u2192{t}" for u, t in sobran[:detalle]],
            )
        )
    return salida


def _render(diferencias: list[Diferencia]) -> str:
    lineas = ["Paridad follows ↔ tablas de origen (ADR-031 §B)", ""]
    lineas.append(f"{'origen':<22}{'origen':>9}{'follows':>9}{'faltan':>8}{'sobran':>8}  estado")
    for d in diferencias:
        estado = "OK" if d.ok else "BLOQUEA"
        lineas.append(
            f"{d.tabla:<22}{d.filas_origen:>9}{d.filas_follows:>9}"
            f"{d.faltan:>8}{d.sobran:>8}  {estado}"
        )
    lineas.append("")

    for d in diferencias:
        if d.ejemplos_faltan:
            lineas.append(f"  {d.tabla}: sin reflejar en follows → {', '.join(d.ejemplos_faltan)}")
        if d.ejemplos_sobran:
            lineas.append(f"  {d.tabla}: en follows sin origen  → {', '.join(d.ejemplos_sobran)}")

    if all(d.ok for d in diferencias):
        lineas.append(
            "\nNinguna fila bloquea: la condición de ADR-031 §B se cumple en esta base. "
            "Mover la lectura a `follows` deja de ser una apuesta."
        )
    else:
        lineas.append(
            "\nNO mover ninguna lectura: cada fila que falta es un seguimiento que el "
            "usuario perdería, y cada descarte que sobra, una licitación que no vería. "
            "Qué hacer: docs/runbooks/cutover-follows.md."
        )
    if any(d.ok and d.sobran for d in diferencias):
        lineas.append(
            "Los favoritos y las empresas que sobran no bloquean, pero revisalos: suelen "
            "ser borrados anteriores a la escritura doble que nadie propagó."
        )
    return "\n".join(lineas)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="salida legible por máquina")
    parser.add_argument(
        "--detalle", type=int, default=5, help="cuántos ejemplos mostrar por lado (def. 5)"
    )
    args = parser.parse_args()

    diferencias = medir(detalle=max(0, args.detalle))
    if args.json:
        print(
            json.dumps(
                {
                    "ok": all(d.ok for d in diferencias),
                    "pares": [d.as_dict() for d in diferencias],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(_render(diferencias))
    return 0 if all(d.ok for d in diferencias) else 1


if __name__ == "__main__":
    raise SystemExit(main())
