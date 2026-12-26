# Empresas dudosas

Cuando un adjudicatario se parece a una empresa que ya tiene ficha pero no se
sabe si es la misma, decide una regla. Hasta el 2026-12-26 cada caso esperaba en
`empresa_review_queue` a que alguien lo resolviera en Competencia › Revisión: ese
día había 756, con 1.338 adjudicaciones sin empresa detrás.

## Qué se decide y con qué regla

`services/empresas_dudosas.py`, en este orden:

| Caso | Decisión | `resolved_by` |
| --- | --- | --- |
| El nombre normalizado no es igual, solo parecido | separar | `auto:nombre_distinto` |
| Dos NIF españoles completos y distintos | separar | `auto:nif_distinto` |
| Los mismos dígitos con la letra A en uno y B en otro (una SA que pasó a SL) | unir | `auto:nif_compatible` |
| Mismo nombre, y las cifras visibles del NIF enmascarado coinciden en su posición | unir | `auto:nif_compatible` |
| Mismo nombre y uno de los dos no trae NIF | unir | `auto:sin_nif` |
| Mismo nombre, el NIF no casa y las dos son sociedades | unir | `auto:misma_sociedad` |
| Mismo nombre, el NIF no casa y alguna puede ser una persona | separar | `auto:nif_incompatible` |

Se aplica en dos sitios: al resolver cada adjudicación nueva, que ya no encola lo
que la regla decide, y en el paso `empresas_dudosas_resolve` del cierre, que vacía
lo pendiente en un minuto como mucho por pasada.

Un NIF enmascarado o de relleno se compara, pero no se guarda como NIF de la ficha
ni sirve para encontrarla.

**Lo que espera.** Si la única ficha con ese nombre mezcla varias empresas, la
decisión se queda en la cola hasta que se separe (ver abajo).

## Deshacer una decisión

Competencia › Revisión › **Automáticas** lista las últimas que tomó una regla y
nadie ha revisado, con su motivo. «Unir» o «Separar» la cambia: mueve los
contratos, el alias y el NIF. Lo que decide una persona no lo vuelve a tocar
ninguna regla.

Lo que resolvió una persona antes de esta versión no se deshace desde ahí.

## Una sola vez: separar las fichas mezcladas

Hasta el 2026-12-24 un NIF enmascarado servía de clave y juntó a personas y
empresas distintas en la misma ficha. El 2026-12-26 había 13.270 fichas con un NIF
así, con 13.794 adjudicaciones. **Lo lanza el propietario**: cambia datos de
producción.

1. Aplicar la migración `v209_revision_empresa_resuelta` (`migrate.yml`).
2. `operaciones-datos.yml` con `operacion: separar-empresas-mezcladas`, sin
   `aplicar`. Cuenta las fichas, las empresas que saldrían y sus adjudicaciones.
3. La misma, con `aplicar`. Separa por lotes y, al acabar, vacía la cola.

Es idempotente: si se corta, se vuelve a lanzar y sigue por lo que quede.

Qué hace con cada ficha:

- Los nombres se agrupan con la similitud de siempre (0,92) o si son las mismas
  palabras en otro orden. El grupo del nombre de la ficha se la queda, así que quien
  la sigue no nota nada.
- Los demás grupos con contratos van a la ficha que ya tenga ese nombre, si las
  reglas la reconocen, o a una nueva.
- Los nombres sin ningún contrato se retiran.
- Las adjudicaciones movidas no cuentan como nuevas para las alertas de
  competidores. Las predicciones de retención de la ficha de origen se borran y las
  rehace el scoring; el histórico sigue a su contrato.

No hay vuelta atrás automática: antes de aplicar, comprobar que hay una copia
reciente ([disaster-recovery.md](disaster-recovery.md)).

## Apagarlo

`EMPRESAS_DUDOSAS_AUTO=false` (por defecto, `true`) devuelve cada duda a la cola y
salta el paso del cierre. `EMPRESAS_DUDOSAS_BUDGET_S` (60) es el tiempo máximo del
paso. Los dos viven en `config/settings_scraper.py` y los lee la ingesta.

## Comprobar que funciona

- Eventos `empresas_dudosas_resueltas` (cuántas unió, separó o dejó esperando) y
  `entity_resolution_batch` (`decididas`) en el log de `scrape-daily`.
- `revisiones_pendientes` en `GET /api/v1/empresas/stats` tiende a cero.
