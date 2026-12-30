/** De qué pantalla se abrió la ficha completa y a cuál vuelve: el origen llega por la URL y no se cree sin más. */
import { expect, it } from "vitest";
import { rutaFichaCompleta, vueltaAlOrigen } from "../origen-ficha";

it.each([
  ["/radar", "&origen=radar"],
  ["/oportunidades/12", "&origen=oportunidades"],
  // Una ruta que no es de ningún espacio no se puede nombrar.
  ["/empresas/B123", ""],
])("desde %s", (pathname, origen) => {
  expect(rutaFichaCompleta("2026/1", pathname)).toBe(`/detalle?lic=2026%2F1&ficha=completa${origen}`);
});

it.each([
  ["radar", { rotulo: "Volver al Radar", href: "/radar?ver=2026%2F1" }],
  ["mi-pipeline", { rotulo: "Volver a la Agenda", href: "/mi-pipeline?ver=2026%2F1" }],
  ["mercado", { rotulo: "Volver a Mercado", href: "/mercado?ver=2026%2F1" }],
  ["detalle", null],
  ["//sitio.malo", null],
  ["/radar", null],
  [null, null],
])("con origen %j", (origen, vuelta) => {
  expect(vueltaAlOrigen(origen, "2026/1")).toEqual(vuelta);
});
