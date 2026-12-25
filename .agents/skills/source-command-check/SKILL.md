---
name: "source-command-check"
description: "Corre lint + typecheck + tests rápidos antes de declarar un cambio listo"
---

# source-command-check

Use this skill when the user asks to run the migrated source command `check`.

## Command Template

Ejecuta el ciclo de validación estándar del proyecto y reporta un resumen conciso.

Pasos (en orden, no abandones si uno falla — sigue al siguiente y reporta todo):

1. **Lint**: `make lint` (ruff check .)
2. **Typecheck**: `make typecheck` (mypy .)
3. **Tests unit rápidos**: `make test-unit` (pytest -m "unit and not slow")

Para cada paso reportá si pasó o falló, con las primeras líneas del error. Un paso que no se pudo ejecutar se reporta como no ejecutado, con el motivo.

Si hay fallos:
- Los causó el cambio que estás haciendo: son parte de la tarea. Arreglalos y volvé a correr el paso.
- Ya estaban, o el usuario pidió solo la comprobación: listá los archivos afectados y no toques nada.

Al final, si todo pasó verde:
- Si el CLI `graphify` está disponible y hubo cambios estructurales (nuevos módulos, renames), recordá correr `graphify update .` o `/graph-refresh`. Sin el CLI, omitilo.
