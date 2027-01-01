/** Ventana de cierre, el recorte local de /detalle: qué llega a la query y qué dice el chip. */
import { expect, it } from "vitest";
import { cierreLabel, cierreParams } from "../_hooks/use-cierre-recorte";

const DESDE = { cierre_desde: "2026-08-26" };
const HASTA = { cierre_hasta: "2026-08-27" };

it.each([
  ["2026-08-26", "2026-08-27", { ...DESDE, ...HASTA }, "Cierra del 26 ago 2026 al 27 ago 2026"],
  // Un solo día, como lo enlaza la carta de cierres del Resumen.
  ["2026-08-26", "2026-08-26", { ...DESDE, cierre_hasta: "2026-08-26" }, "Cierra el 26 ago 2026"],
  [null, "2026-08-27", HASTA, "Cierra hasta el 27 ago 2026"],
  ["2026-08-26", null, DESDE, "Cierra desde el 26 ago 2026"],
  // El backend responde 422 a una fecha ilegible, y un 422 vacía la tabla: no viaja.
  ["27/08/2026", "mañana", {}, null],
  [null, null, {}, null],
])("de %s a %s", (desde, hasta, params, rotulo) => {
  expect(cierreParams(desde, hasta)).toEqual(params);
  expect(cierreLabel(params)).toBe(rotulo);
});
