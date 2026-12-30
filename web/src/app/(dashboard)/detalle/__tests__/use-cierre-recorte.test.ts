/** Ventana de cierre, el recorte local de /detalle: qué llega a la query y qué dice el chip. */
import { expect, it } from "vitest";
import { cierreLabel, cierreParams } from "../_hooks/use-cierre-recorte";

const DESDE = { cierre_desde: "2026-08-26" };
const HASTA = { cierre_hasta: "2026-08-27" };

it.each([
  ["2026-08-26", "2026-08-27", { ...DESDE, ...HASTA }, "Cierra 2026-08-26 → 2026-08-27"],
  [null, "2026-08-27", HASTA, "Cierra hasta 2026-08-27"],
  ["2026-08-26", null, DESDE, "Cierra desde 2026-08-26"],
  // El backend responde 422 a una fecha ilegible, y un 422 vacía la tabla: no viaja.
  ["27/08/2026", "mañana", {}, null],
  [null, null, {}, null],
])("de %s a %s", (desde, hasta, params, rotulo) => {
  expect(cierreParams(desde, hasta)).toEqual(params);
  expect(cierreLabel(params)).toBe(rotulo);
});
