# Empresas dudosas

Cuando un adjudicatario se parece a una empresa que ya tiene ficha pero no se
sabe si es la misma, decide una regla. Hasta el 2026-12-26 cada caso esperaba en
`empresa_review_queue` a que alguien lo resolviera en Competencia › Revisión: ese
día había 756, con 1.338 adjudicaciones sin empresa detrás.

## Qué se decide y con qué regla

`services/empresas_dudosas.py`, en este orden:

| Caso | Decisión | `resolved_by` |
| --- | --- | --- |
| Su NIF ya es uno de los de esa ficha, con cualquier nombre | unir | `auto:mismo_nif` |
| El nombre normalizado no es igual, solo parecido | separar | `auto:nombre_distinto` |
| La ficha es de una UTE y quien llega, con ese mismo nombre, trae un NIF que no es de UTE | separar | `auto:nif_incompatible` |
| Dos NIF españoles completos y distintos | separar | `auto:nif_distinto` |
| Los mismos dígitos con la letra A en uno y B en otro (una SA que pasó a SL) | unir | `auto:nif_compatible` |
| Mismo nombre, y las cifras visibles del NIF enmascarado coinciden en su posición | unir | `auto:nif_compatible` |
| Mismo nombre, la ficha no tiene NIF y quien llega puede ser una persona | separar | `auto:sin_nif` |
| Mismo nombre y uno de los dos no trae NIF | unir | `auto:sin_nif` |
| Mismo nombre, el NIF no casa y las dos son sociedades | unir | `auto:misma_sociedad` |
| Mismo nombre, el NIF no casa y alguna puede ser una persona, o el nombre es un alias de la ficha que no se parece al suyo | separar | `auto:nif_incompatible` |

Se aplica en dos sitios: al resolver cada adjudicación nueva, que ya no encola lo
que la regla decide, y en el paso `empresas_dudosas_resolve` del cierre, que vacía
lo pendiente en un minuto como mucho por pasada.

Un NIF enmascarado o de relleno se compara, pero no se guarda como NIF de la ficha
ni sirve para encontrarla. Un código con menos de cinco cifras («ORG0002», «US2»)
no es un NIF: cuenta como si no lo trajera.

**Las UTE.** Solo las identifican su nombre y un NIF que empiece por U. La fuente
las publica a veces con el NIF de un socio: en los contratos que entran, ni se
guarda en la ficha de la UTE ni lleva a la de esa empresa, y los de la empresa no
van a la UTE, salvo que una persona las haya unido en la cola. Los que ya estaban
enlazados no se mueven. Si la ficha de una UTE guarda el NIF de una empresa, pasa a
la de esa empresa en cuanto llega un contrato suyo. Una ficha que recibe un NIF con U
queda marcada como UTE, y los socios solo se leen de fichas que lo son.

`ESB12345674` es el mismo NIF que `B12345674`: la ficha lo guarda sin el prefijo.

**Qué fichas son de un cliente.** Llevar un NIF que declaró la organización no
basta: también cuentan el nombre de la ficha y lo que dicen sus contratos
(`fichas_de_organizacion`, en `db/repositories/organization_nifs.py`). Si un cliente
no ve como suya la ficha de su empresa, que declare su razón social en Equipo ›
Organización. Los contratos con su NIF se le reconocen siempre.

**Lo que espera.** Si la única ficha con ese nombre mezcla varias empresas, la
decisión se queda en la cola hasta que se separe (ver abajo). Si la separación ya
terminó y la ficha no se pudo separar, a los 30 días en la cola se le da ficha
propia (`auto:mezcla_sin_separar`).

## Deshacer una decisión

Competencia › Revisión › **Automáticas** lista las que tomó una regla y nadie ha
revisado, con su motivo y de la más reciente a la más antigua. Van de cien en cien,
y **Unidas** o **Separadas** dejan solo esas. «Unir» o «Separar» la cambia: mueve los
contratos, el alias y el NIF. Lo que decide una persona no lo vuelve a tocar
ninguna regla.

Lo que resolvió una persona antes de esta versión no se deshace desde ahí.

## Separar las fichas mezcladas

Hasta el 2026-12-24 un NIF enmascarado servía de clave y juntó a personas y
empresas distintas en la misma ficha. El 2026-12-30 eran 13.263 fichas, con 14.048
adjudicaciones. Las separa sola la pasada nocturna, con el reproceso
`separar-empresas`: el 1 % la primera noche y hasta 3.000 fichas cada una de las
siguientes. Cómo se protege está en [reprocesos.md](reprocesos.md#reparaciones-protegidas).

Al terminar, y no antes, corre `empresas`, que da ficha a las adjudicaciones que
seguían sin ella, y el cierre siguiente resuelve lo que esperaba en la cola.

Qué hace con cada ficha:

- Los nombres se agrupan con la similitud de siempre (0,92) o si son las mismas
  palabras en otro orden. El grupo del nombre de la ficha se la queda, así que quien
  la sigue no nota nada.
- Los demás grupos con contratos van a la ficha que ya tenga ese nombre, si las
  reglas la reconocen, o a una nueva.
- Los nombres sin ningún contrato se retiran.
- Los socios de una UTE se rehacen con los nombres que se queda cada ficha.
- Las adjudicaciones movidas no cuentan como nuevas para las alertas de
  competidores. Las predicciones de retención de la ficha de origen se borran y las
  rehace el scoring; el histórico sigue a su contrato.

**Cómo va.** El estado es la fila `separar-empresas:v1` de `registros_mantenimiento`:

```sql
SELECT datos FROM registros_mantenimiento
WHERE tipo = 'reparacion' AND periodo = 'separar-empresas:v1';
```

`contadas` y `hechas` dan el avance. `apartadas` son las fichas que no pasaron la
comprobación, con sus intentos; con dos, se quedan como estaban y las cuenta el
informe mensual. `descartada` quiere decir que fallaron los dos ensayos.

**Deshacerla.** *Run workflow* de `reprocesos.yml` con `deshacer: separar-empresas`,
dentro de los 30 días que dura el diario. Una ficha que cambió después, a mano o
porque la ingesta le puso su NIF, se queda separada, con las que salieron de ella. No
vuelve a separar hasta que se pida con `rehacer` o suba la versión.

**Lo que decidió una persona** se mueve con su nombre: si aceptó «Marcos» en una ficha
que además mezclaba a otros, la decisión pasa a la ficha de Marcos.

## Apagarlo

En GitHub, *Settings › Secrets and variables › Actions › Variables*, crear la
variable de repositorio `EMPRESAS_DUDOSAS_AUTO` con el valor `false`, en minúsculas.
Desde la siguiente ejecución cada duda vuelve a la cola y se salta el paso del
cierre. Borrarla lo vuelve a encender. `EMPRESAS_DUDOSAS_BUDGET_S` (60) es el tiempo
máximo del paso, en segundos.

Los dos ajustes viven en `config/settings_scraper.py`. Los reciben `scrape-daily.yml`
y `scrape-bulk.yml`; `operaciones-datos.yml` y `reprocesos.yml`, solo el primero. Un cambio en
Render no afecta: allí no corre la ingesta.

## Comprobar que funciona

- Eventos `empresas_dudosas_resueltas` (cuántas unió, separó o dejó esperando) y
  `entity_resolution_batch` (`decididas`) en el log de `scrape-daily`.
- `revisiones_pendientes` en `GET /api/v1/empresas/stats` tiende a cero.
