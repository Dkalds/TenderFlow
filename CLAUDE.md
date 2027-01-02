# CLAUDE.md

@AGENTS.md

Lo que sigue es lo propio de Claude Code. Las reglas de cada área están en
`.claude/rules/` y se cargan solas al abrir un fichero que cubren.

## Skills

Se cargan con la herramienta Skill antes de la primera edición, según la ruta.
Las filas se suman, y al entrar en un área nueva a mitad de tarea se vuelve a
mirar la tabla:

| Ruta | Skill |
| --- | --- |
| cualquier `.py`, `.ts` o `.tsx` del repo | `ponytail` (argumento lite) |
| `web/src/**` | `impeccable` |
| `db/**/*.py` fuera de `db/alembic/` | `supabase-postgres-best-practices` |
| `db/alembic/**` | `sqlalchemy-alembic-expert-best-practices-code-review` |

- Un hook bloquea la edición si falta alguno. Solo ve Edit, Write y MultiEdit:
  el código del repo no se reescribe desde Bash (heredoc, `sed -i`, un script).
- También se cargan `pandas-pro` y `scikit-learn` cuando la
  tarea encaja con ese skill; de estos solo ves el nombre en el listado.
- `impeccable` no termina al cargarlo: todo cambio en `web/src/` incluye mirar
  las pantallas renderizadas en local. Un PR no tiene vista previa de Vercel: solo
  las ramas `preview/…`. Si no se pudo ver, se dice antes del commit.
- En `web/`, `ponytail` decide qué se construye y el skill de diseño, el acabado.
  Accesibilidad y estados vacíos o de error no son recortables.
- `.claude/settings.json` oculta en `skillOverrides` los skills genéricos que
  chocan con el repo o actúan fuera de él; siguen disponibles si el usuario los
  escribe con `/`.

## Subagentes

- **`revisor`**: antes de abrir el PR de un cambio de código. Pasale el rango del
  diff y lo que pidió el usuario, sin tus conclusiones, y nombrá las cifras que
  vale la pena contrastar. Verificá sus hallazgos antes de aplicarlos. Si se
  queda sin turnos, pedile con SendMessage el informe de lo que tenga.
- **`ci-log`**: cuando falla un check de CI. Pasale `owner`, `repo` y `job_id`;
  devuelve el step y su error literal. Esos logs no se leen en la sesión principal:
  acaban en cientos de líneas del contenedor de Postgres.

## Commands

`/check`, `/area <nombre>`, `/find-improvements`, `/graph-refresh` y, después del
merge, `/cerrar`.

## Entorno

- El hook de arranque dice qué le falta al checkout y qué PR y ramas hay en
  curso; lo que avise se resuelve antes de dar por malo un test. El detalle está
  en [docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md) §2.2.
- Si la sesión exporta configuración de la app (`DATABASE_URL`, `ENV=prod`), gana
  sobre `.env` y un script apuntaría a esa base. Tests y scripts se lanzan con
  el entorno limpio y el `.venv` delante, si lo hay:
  `env -i PATH="$PWD/.venv/bin:$PATH" HOME="$HOME" ENV=dev make test-unit`.
- En una sesión remota no hay `graphify`: se navega con
  `python scripts/code_map.py`.
