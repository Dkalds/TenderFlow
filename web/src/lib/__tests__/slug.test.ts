import { describe, expect, it } from "vitest";
import {
  CCAA_SIN_ASIGNAR,
  esSlugOrgano,
  rutaHubCcaa,
  rutaHubCpv,
  rutaHubOrgano,
  rutaLicitacion,
  slugificar,
} from "../slug";

describe("slugificar", () => {
  it("pliega los diacríticos en vez de comérselos", () => {
    expect(slugificar("Contratación Pública")).toBe("contratacion-publica");
  });

  it.each([
    ["una racha de no alfanuméricos es un solo guion", "Obras   //  varias --- 2026", "obras-varias-2026"],
    ["no deja guiones sueltos en los extremos", "  ¡Suministro!  ", "suministro"],
    ["queda vacío si no hay nada que slugificar", "¿¡—!?", ""],
    // El corte cae justo detrás de un guion, que el trim anterior no puede prever.
    ["recorta a 80 sin dejar un guion colgando", `${"a".repeat(79)} palabra`, "a".repeat(79)],
  ])("%s", (_caso, texto, slug) => {
    expect(slugificar(texto)).toBe(slug);
  });
});

describe("rutaLicitacion", () => {
  it("deja la referencia suelta en su propio segmento: base64url puede llevar guiones", () => {
    expect(rutaLicitacion({ ccaa: "Comunidad de Madrid", titulo: "Servicio de mantenimiento", ref: "ab-c_d" })).toBe(
      "/licitaciones/comunidad-de-madrid/servicio-de-mantenimiento/ab-c_d",
    );
  });

  it("usa una reserva de slug para que un título impronunciable no rompa la ruta", () => {
    expect(rutaLicitacion({ ccaa: null, titulo: "¿?", ref: "R1" })).toBe(
      `/licitaciones/${CCAA_SIN_ASIGNAR}/licitacion/R1`,
    );
  });
});

describe("rutas de los hubs", () => {
  it("la comunidad va slugificada", () => {
    expect(rutaHubCcaa("Castilla y León")).toBe("/licitaciones/castilla-y-leon");
  });

  it.each([null, undefined, "", "   ", "—"])("sin comunidad utilizable (%s), el hub de reserva", (ccaa) => {
    expect(rutaHubCcaa(ccaa)).toBe("/licitaciones/sin-comunidad");
  });

  it.each([
    ["72-00.00.00", "/cpv/72000000"],
    ["7200000012345", "/cpv/72000000"],
    ["sin-codigo", "/cpv/"],
  ])("del CPV %s quedan ocho dígitos como mucho: %s", (cpv, ruta) => {
    expect(rutaHubCpv(cpv)).toBe(ruta);
  });

  it("cuelga el slug que da el backend del índice de órganos, sin tocarlo", () => {
    expect(rutaHubOrgano("ayuntamiento-de-madrid")).toBe("/licitaciones/organo/ayuntamiento-de-madrid");
  });
});

// Decide si un segmento de la URL se le pregunta a la API.
describe("esSlugOrgano", () => {
  it.each(["ayuntamiento-de-madrid", "aena", "consorci-2030", "a"])("acepta «%s»", (slug) => {
    expect(esSlugOrgano(slug)).toBe(true);
  });

  it.each([
    ["guion al final", "ayuntamiento-"],
    ["guion al principio", "-ayuntamiento"],
    ["dos guiones seguidos", "ayuntamiento--madrid"],
    ["barra detrás de un slug válido", "ayuntamiento/otra-cosa"],
    ["mayúsculas", "Ayuntamiento"],
    ["espacio detrás de un slug válido", "ayuntamiento madrid"],
    ["cadena vacía", ""],
  ])("rechaza un slug con %s", (_caso, slug) => {
    expect(esSlugOrgano(slug)).toBe(false);
  });
});
