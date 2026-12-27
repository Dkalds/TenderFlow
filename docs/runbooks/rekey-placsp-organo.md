# Registro: re-key de las licitaciones PLACSP a `placsp:<órgano>:<expediente>`

**Estado**: **ejecutado y cerrado**. La re-key (`v164`) y su corrección (`v167`)
están en producción; el último run fue el 2026-11-01. Comprobado el 2026-12-27: 0 filas de la
familia sin `organo_ref_fuente` y todas las claves con la forma nueva. No queda
nada que lanzar: el workflow y los scripts del relleno, las colisiones, el
inventario de pisadas y la limpieza de hijas se retiraron; están en el historial
de git (`git log --diff-filter=D -- .github/workflows/rekey-placsp.yml`).

Decisión: [ADR-038](../adr/ADR-038-clave-de-placsp-acotada-por-organo.md). Diseño
y cifras: [RFC de identidad PLACSP](../rfc/2026-10-24-rfc-identidad-placsp-organo-expediente.md).
Gemelo de [rekey-pscp-id-externo.md](rekey-pscp-id-externo.md).

## Qué se hizo

1. **`v163`**: columna `organo_ref_fuente` y tabla `licitaciones_id_anterior`.
2. **Relleno** de `organo_ref_fuente` cruzando por `idEvl` con los ZIP mensuales.
   Quedaron 21 filas sin resolver, todas de prueba (`E2E-*`, `LIC-SMOKE-*`), y se
   borraron.
3. **Colisiones** (2026-10-31): el incidente #577 había escrito 7.380 filas con la
   clave nueva antes de migrar. Se borraron las que tenían gemela vieja y ningún
   dato de usuario, y las filas huérfanas que dejaron en `mat_clusters`.
4. **`v164`**: cada fila, sus hijas y los datos de usuario a la clave nueva, con un
   alias por id viejo. 2026-11-06: 25.194 ids anteriores redirigidos.
5. **`v167`** (2026-10-31): 452 filas llevaban en la clave un órgano antiguo,
   porque el relleno corrió por tramos en paralelo y se quedó con el primero que
   vio cada tramo. La corrección salió de un mapa fijo generado desde los ZIP.
6. **Reingesta** y limpieza de las hijas contaminadas:
   [reingesta-unica-placsp.md](reingesta-unica-placsp.md).

## Lo que sigue vivo

- **Los ids viejos resuelven** por `licitaciones_id_anterior`
  (`db/repositories/identidad.py::resolver_id_licitacion`): la API con
  `Deprecation` hasta el 2027-04-30 y la ficha pública con 308 sin fecha de fin.
  Ese día se retira la resolución en la API (la 308 se queda) y este registro se
  mueve a `docs/archive/runbooks/`.
- **Vigilancia**: `placsp_sin_identificador_de_organo`,
  `placsp_organo_por_respaldo_*` en los `detalles` del run y
  `placsp_colision_expediente_total` tienen que seguir en 0 o casi.

## Si hiciera falta otra re-key

- La ingesta se para **antes** del merge y no vuelve hasta migrar: un expediente
  republicado entre medias entra como fila nueva junto a la vieja y la migración
  aborta.
- Un relleno por tramos en paralelo no ve los conflictos que cruzan tramos: se lee
  todo en una sola pasada y gana el valor más reciente.
- La próxima revisión cubre toda FK a `licitaciones`: lo comprueba
  `tests/test_v164_identidad_placsp_rekey_migration.py`.

## Rollback

`v164` no tiene `downgrade` y ya no se puede deshacer: tras la reingesta hay
expedientes que solo existen con la clave nueva, y la inversa volvería a juntar los
de órganos distintos.
