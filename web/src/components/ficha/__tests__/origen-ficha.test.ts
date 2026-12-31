/** De qué pantalla se abrió la ficha completa y a cuál vuelve: el origen llega por la URL y no se cree sin más. */
import { expect, it } from "vitest";
import { rutaFichaCompleta, vueltaAlOrigen } from "../origen-ficha";

it.each([
  ["/radar", "&origen=%2Fradar"],
  ["/radar?bandeja=siguiendo&orden=plazo", "&origen=%2Fradar%3Fbandeja%3Dsiguiendo%26orden%3Dplazo"],
  ["/oportunidades/12", "&origen=%2Foportunidades%2F12"],
  // Una ruta que no es de ningún espacio no se puede nombrar.
  ["/empresas/B123", ""],
])("desde %s", (pantalla, origen) => {
  expect(rutaFichaCompleta("2026/1", pantalla)).toBe(`/detalle?lic=2026%2F1&ficha=completa${origen}`);
});

it.each([
  ["/radar", { rotulo: "Volver al Radar", href: "/radar?ver=2026%2F1" }],
  // La bandeja, el orden y los filtros se conservan; la ficha que se abre es la que se estaba viendo.
  [
    "/radar?bandeja=siguiendo&ccaa=Galicia&ver=2026%2F9",
    { rotulo: "Volver al Radar", href: "/radar?bandeja=siguiendo&ccaa=Galicia&ver=2026%2F1" },
  ],
  ["/organos/ficha?cuenta=3", { rotulo: "Volver a Órganos", href: "/organos/ficha?cuenta=3&ver=2026%2F1" }],
  ["/mi-pipeline", { rotulo: "Volver a la Agenda", href: "/mi-pipeline?ver=2026%2F1" }],
  ["/detalle?q=sap", null],
  ["/empresas/B123", null],
  ["//sitio.malo/radar", null],
  ["/\\sitio.malo/radar", null],
  ["/.//sitio.malo/radar", null],
  ["/radar/..//sitio.malo/radar", null],
  ["https://sitio.malo/radar", null],
  ["javascript:alert(1)", null],
  ["//", null],
  ["radar", null],
  [null, null],
])("con origen %j", (origen, vuelta) => {
  expect(vueltaAlOrigen(origen, "2026/1")).toEqual(vuelta);
});
