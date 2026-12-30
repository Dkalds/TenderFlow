---
paths:
  - "db/**"
---

# Persistencia (`db/`)

- `db/repositories/*` (clases) y `db/*.py` (funciones de módulo) son el mismo
  estrato: ninguno se migra al otro por estilo. Los fragmentos SQL constantes
  viven en `db/sql_fragments.py`; `services/` los importa de allí e interpola con
  `# noqa: S608` justificado en la línea.
- TID251 prohíbe abrir `db.connection.connect`/`connect_read` (también por los
  alias de `db.database`) fuera de `db/` y `tests/`; no detecta un literal SQL
  suelto, que tampoco va ahí (AGENTS.md §3.10). Su lista de
  excepciones está vacía y así se queda.
- Postgres es el único motor. El código es síncrono: un ejemplo `async` de un
  skill no aplica.

## Esquema y migraciones

- Las condiciones para tocar `db/alembic/` están en AGENTS.md §6. Un cambio
  irreversible de schema necesita además un RFC (§5).
- Una migración que ya está en `origin/master` no se edita: va una revisión nueva.
  Un hook bloquea la edición.
- **Tabla nueva**: se clasifica en `mcp_server/catalogo.py` (visible, con columnas
  excluidas u oculta; con credenciales, oculta) y se regenera el SQL del rol con
  `python scripts/gen_mcp_grants.py`. Ese SQL se reaplica solo detrás de la
  migración ([runbook](../../docs/runbooks/mcp-interno.md)).
- **Una migración aditiva se aplica sola al mergear**; cualquier otra para la
  entrega hasta que alguien la lance ([ADR-042](../../docs/adr/ADR-042-entrega-automatica-tras-ci.md)).
  `python scripts/clasificar_migracion.py` dice cuál es la tuya. Si no lo es, el PR
  lleva una línea «Migración: quién la aplica y cuándo» (`check_pr.py`). Si pasa el filtro
  pero necesita una ventana, declará `ENTREGA_AUTOMATICA = False` en su módulo.
- **Una no aditiva se parte en dos** ([ADR-047](../../docs/adr/ADR-047-ampliar-contraer-y-ensayar.md)):
  primero la que amplía, con el código que ya no usa lo viejo; 7 días después, la que
  contrae, con `PREPARADA_POR = "<la primera>"`. Cada restricción nueva declara además en
  `COMPROBACION_PREVIA` su consulta, que cuenta las filas que la incumplen. Lo que cambia
  filas es una reparación, no una migración. Una tabla o columna se renombra a
  `retirada_…` y se borra a los 30 días, con el OK del propietario. Lo comprueba el PR
  (`scripts/contraer_migracion.py`).
- El MCP y la CLI de Supabase sirven para leer: aquí el esquema cambia solo por
  Alembic.

Antes de tocar importes, órganos, identidad, `follows` o eventos, leé el ADR de
AGENTS.md §7. Reparto de módulos: [ADR-022](../../docs/adr/ADR-022-frontera-de-persistencia.md).
Esquema: [database-schema.md](../../docs/database-schema.md).
