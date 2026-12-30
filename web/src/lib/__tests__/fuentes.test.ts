import { describe, it, expect } from "vitest";
import { fuenteLinkLabel, fuenteOrigen } from "@/lib/fuentes";

/** Vale para cualquier portal: la etiqueta nunca promete un sitio que no es. */
const GENERICA = "Ver en la plataforma del comprador";

describe("fuenteLinkLabel", () => {
  it.each([
    ["placsp", "Ver en PLACSP"],
    ["pscp", "Ver en PSCP"],
    ["euskadi_rss", "Ver en Contratación Pública de Euskadi"],
    ["galicia_rss", "Ver en Contratos de Galicia"],
    // Los conectores derivados de PLACSP y sus lotes de backfill son el mismo portal.
    ["placsp_watched_company_awards", "Ver en PLACSP"],
    ["placsp_watched_company_awards_bulk_202601", "Ver en PLACSP"],
    [" PLACSP ", "Ver en PLACSP"],
    ["navarra_rss", GENERICA],
    [null, GENERICA],
    [undefined, GENERICA],
    ["   ", GENERICA],
  ])("la fuente «%s» se rotula «%s»", (fuente, etiqueta) => {
    expect(fuenteLinkLabel(fuente)).toBe(etiqueta);
  });

  // El conector de TED prefiere el enlace a los pliegos del comprador: su `url`
  // no siempre lleva a TED.
  it.each([
    ["ted", "https://ted.europa.eu/es/notice/123/pdf", "Ver en TED"],
    ["ted", "https://www.ted.europa.eu/es/notice/123", "Ver en TED"],
    [" TED ", "https://ted.europa.eu/es/notice/1/pdf", "Ver en TED"],
    ["ted", "https://contrataciondelestado.es/wps/poc?uri=deeplink", GENERICA],
    ["ted", "https://contractaciopublica.cat/ca/detall/1", GENERICA],
    // Un host que solo *contiene* el de TED no es TED.
    ["ted", "https://ted.europa.eu.evil.example/x", GENERICA],
    ["ted", "no-es-una-url", GENERICA],
    ["ted", undefined, GENERICA],
    ["ted", null, GENERICA],
  ])("«%s» con enlace %s se rotula «%s»", (fuente, url, etiqueta) => {
    expect(fuenteLinkLabel(fuente, url)).toBe(etiqueta);
  });
});

describe("fuenteOrigen", () => {
  it.each([
    ["placsp", "PLACSP"],
    ["ted", "TED"],
    ["pscp", "PSCP"],
    ["euskadi_rss", "Euskadi"],
    ["galicia_rss", "Galicia"],
    ["placsp_watched_company_awards", "PLACSP"],
    [" PLACSP ", "PLACSP"],
  ])("«%s» se nombra «%s»", (fuente, corta) => {
    expect(fuenteOrigen(fuente)?.corta).toBe(corta);
  });

  it("da también el nombre completo, y no inventa un portal que no conoce", () => {
    expect(fuenteOrigen("placsp")?.nombre).toBe("Plataforma de Contratación del Sector Público");
    expect(fuenteOrigen("nueva_fuente")).toEqual({ corta: "Otra", nombre: "Otra plataforma de contratación" });
    expect(fuenteOrigen(null)).toBeNull();
    expect(fuenteOrigen("")).toBeNull();
  });
});
