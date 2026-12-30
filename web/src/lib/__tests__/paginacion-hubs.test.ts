import { describe, expect, it } from "vitest";
import {
  destinoPaginaInterna,
  esRutaPaginacionInterna,
  paginaDeQuery,
  paginaDeSegmento,
  rutaPublicaDePagina,
} from "@/lib/paginacion-hubs";

/**
 * La URL `?p=N` está indexada, la enlaza la paginación y la declara el
 * canonical: aquí van los casos con nombre. El circuito entero (enlace, rewrite
 * y página interna) lo prueba `paginacion-hubs.property.test.ts`.
 */

const query = (texto: string) => new URLSearchParams(texto);

describe("paginaDeQuery", () => {
  // Las rarezas de `Number()` son a propósito: son las URLs que ya funcionaban.
  it.each([
    ["p=2", 2],
    ["p=3.0", 3],
    ["p=03", 3],
    ["p=+5", 5],
    ["p=%203%20", 3],
    ["p=1e1", 10],
    ["p=0x10", 16],
    ["p=9007199254740993", 9007199254740992],
  ])("?%s es la página %d", (texto, pagina) => {
    expect(paginaDeQuery(query(texto).getAll("p"))).toBe(pagina);
  });

  it.each([
    "",
    "p=1",
    "p=0",
    "p=-4",
    "p=abc",
    "p=2.5",
    "p=",
    "p",
    "p=Infinity",
    "p=1e400",
    "p=3&p=4",
    "p=3&p=3",
    "q=7",
  ])("?%s es la página 1", (texto) => {
    expect(paginaDeQuery(query(texto).getAll("p"))).toBe(1);
  });
});

describe("paginaDeSegmento", () => {
  it.each([2, 37, Number.MAX_SAFE_INTEGER])("lee la página %d", (pagina) => {
    expect(paginaDeSegmento(String(pagina))).toBe(pagina);
  });

  it.each(["1", "0", "-2", "02", "2.5", "abc", "", " 2", "1e+21", "9007199254740993"])(
    "%j no lo escribe nunca el proxy: null (404 en la página)",
    (segmento) => {
      expect(paginaDeSegmento(segmento)).toBeNull();
    },
  );
});

describe("rutaPublicaDePagina", () => {
  it("la página 1 va sin query y el resto con ?p=", () => {
    expect(rutaPublicaDePagina("/cpv/72", 1)).toBe("/cpv/72");
    expect(rutaPublicaDePagina("/cpv/72", 4)).toBe("/cpv/72?p=4");
  });
});

describe("destinoPaginaInterna", () => {
  it.each(["", "p=1", "p=abc", "p=0", "p=3&p=4"])("un hub con ?%s es la página 1: sin rewrite", (texto) => {
    expect(destinoPaginaInterna("/licitaciones/madrid", query(texto))).toBeNull();
  });

  it.each([
    "/licitaciones",
    // El índice de órganos es hermano estático de `[ccaa]`: reescribirlo lo
    // convertiría en el hub de la comunidad «organo».
    "/licitaciones/organo",
    "/licitaciones/%6Frgano",
    "/cpv",
    "/licitaciones/madrid/obras/EXP-1",
    "/aviso-legal",
    "/",
    "/resumen",
  ])("%s no es un hub que pagine", (ruta) => {
    expect(destinoPaginaInterna(ruta, query("p=2"))).toBeNull();
  });

  it("conserva la codificación del hub para que Next decodifique igual que en la página 1", () => {
    expect(destinoPaginaInterna("/licitaciones/catalu%C3%B1a", query("p=2"))).toBe(
      "/hub-paginado/licitaciones/catalu%C3%B1a/2",
    );
  });
});

describe("esRutaPaginacionInterna", () => {
  it.each([
    ["/hub-paginado", true],
    // Una secuencia `%` inválida no la saca del prefijo.
    ["/hub-paginado/licitaciones/%E0%A4%A/2", true],
    ["/", false],
    ["/hub-paginadox", false],
    ["/licitaciones/hub-paginado", false],
    ["/hub", false],
    ["/licitaciones/madrid", false],
  ])("%s: %s", (ruta, interna) => {
    expect(esRutaPaginacionInterna(ruta)).toBe(interna);
  });
});
