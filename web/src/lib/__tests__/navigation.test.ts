import { describe, it, expect } from "vitest";
import {
  ALL_PAGES,
  findPage,
  pageGlobalFilterKeys,
  pageOptInFilterKeys,
  pathUsesGlobalFilters,
} from "@/lib/navigation";

describe("catálogo de páginas", () => {
  it("findPage encuentra una página por su slug, con su sección", () => {
    expect(findPage("resumen")).toMatchObject({ slug: "resumen", label: "Resumen", section: "Inicio" });
    expect(findPage("competidores")?.slug).toBe("competidores");
    expect(findPage("nonexistent")).toBeUndefined();
    expect(findPage("/nonexistent")).toBeUndefined();
  });

  it("describe las páginas sin jerga de implementación", () => {
    const jerga = /(RAG|corpus|dataset|scraping|DLQ|heatmap|treemap|ARIMA|keywords?)/i;
    for (const page of ALL_PAGES) expect(page.description, page.slug).not.toMatch(jerga);
  });
});

/**
 * Un espacio no declara sus filtros a mano: sin `?vista=` ofrece la unión de las
 * rutas que absorbe, y con ella manda la vista. Es lo que evita que una pantalla
 * pinte una barra de ámbito que no filtra nada.
 */
describe("contrato de filtros", () => {
  it.each([
    ["/ops", undefined, false],
    ["/mercado", undefined, true],
    // La barra aparece igual: la Agenda declara un subconjunto de filtros.
    ["/mi-pipeline", undefined, false],
    ["/competencia", undefined, true],
    ["/competencia", null, true],
    ["/competencia", "competidores", true],
    ["/competencia", "empresas", false],
    // No absorbe ruta: hereda el contrato del espacio que fue (`ESPACIOS_ABSORBIDOS`).
    ["/competencia", "revision", false],
    ["/oportunidades", undefined, false],
    ["/oportunidades", "tablero", false],
    ["/direccion", undefined, false],
    ["/ajustes", "claves", false],
    ["/cuentas/12", undefined, true],
    ["/ruta-que-no-existe", undefined, true],
  ])("%s, vista %s: ¿lee el ámbito? %s", (ruta, vista, lee) => {
    expect(pathUsesGlobalFilters(ruta, vista)).toBe(lee);
  });

  it.each([
    // Basta con que un corte los aplique todos para que el espacio los ofrezca todos.
    ["/mercado", undefined, null],
    ["/mercado", "no-existe", null],
    ["/mercado", "tiempo", null],
    ["/mercado", "geografia", ["fecha", "tecnologia"]],
    ["/mercado", "renovaciones", ["q", "ccaa", "tecnologia", "importe"]],
    ["/mercado", "tecnologias", ["fecha", "ccaa"]],
    // Vistas retiradas: los filtros de la que se abre en su lugar.
    ["/mercado", "clusters", ["fecha", "ccaa"]],
    ["/mercado", "proyectos", ["fecha", "ccaa"]],
    ["/detalle", undefined, null],
    ["/radar", undefined, ["tecnologia"]],
    ["/mi-pipeline", undefined, ["tecnologia", "ccaa"]],
    ["/competencia", "competidores", ["fecha", "ccaa", "tecnologia", "estado", "importe"]],
    // Unión de Competidores y UTE; Empresas no lee el ámbito y no cuenta como «todos».
    ["/competencia", null, ["fecha", "ccaa", "tecnologia", "estado", "importe"]],
    ["/competencia/empresa/42", undefined, ["fecha", "ccaa", "tecnologia", "importe"]],
  ])("%s, vista %s: ofrece %j", (ruta, vista, claves) => {
    expect(pageGlobalFilterKeys(ruta, vista)).toEqual(claves);
  });

  it.each([
    ["/detalle", undefined, ["procedimiento", "provincia", "importe_max"]],
    ["/mercado", "renovaciones", ["procedimiento", "provincia", "importe_max"]],
    ["/mercado", "geografia", []],
    ["/mercado", undefined, []],
    ["/radar", undefined, []],
  ])("%s, vista %s: los opcionales que aplica son %j", (ruta, vista, claves) => {
    expect(pageOptInFilterKeys(ruta, vista)).toEqual(claves);
  });
});
