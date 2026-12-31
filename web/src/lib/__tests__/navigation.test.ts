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
 * Un espacio no declara sus filtros a mano: ofrece los de la vista que se mira, y
 * sin `?vista=` esa es la primera. Es lo que evita que una pantalla pinte una
 * barra de ámbito que no filtra nada.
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
    ["/mi-perfil", "cuenta", false],
    // Lo que sigue el equipo y la ficha no dependen del ámbito; las listas de todo el mercado, sí.
    ["/organos", undefined, false],
    ["/organos", "seguidos", false],
    ["/organos", "todos", true],
    ["/organos", "reparto", true],
    ["/organos/ficha", undefined, false],
    ["/organos/ficha", "todos", false],
    ["/ruta-que-no-existe", undefined, true],
  ])("%s, vista %s: ¿lee el ámbito? %s", (ruta, vista, lee) => {
    expect(pathUsesGlobalFilters(ruta, vista)).toBe(lee);
  });

  it.each([
    ["/mercado", undefined, null],
    ["/mercado", "no-existe", null],
    ["/mercado", "tiempo", null],
    ["/mercado", "geografia", ["fecha", "tecnologia"]],
    ["/mercado", "tecnologias", ["fecha", "ccaa"]],
    // Vistas retiradas: los filtros de la que se abre en su lugar.
    ["/mercado", "clusters", ["fecha", "ccaa"]],
    ["/mercado", "proyectos", ["fecha", "ccaa"]],
    ["/detalle", undefined, null],
    ["/radar", undefined, ["tecnologia"]],
    // Pendiente no busca ni acota por importe: esos son de su otra pestaña.
    ["/mi-pipeline", undefined, ["tecnologia", "ccaa"]],
    ["/mi-pipeline", "agenda", ["tecnologia", "ccaa"]],
    ["/mi-pipeline", "renovaciones", ["q", "ccaa", "tecnologia", "importe"]],
    ["/mi-pipeline", "horizonte", ["q", "ccaa", "tecnologia", "importe"]],
    ["/competencia", "competidores", ["fecha", "ccaa", "tecnologia", "estado", "importe"]],
    ["/competencia", null, ["fecha", "ccaa", "tecnologia", "estado", "importe"]],
    ["/competencia/empresa/42", undefined, ["fecha", "ccaa", "tecnologia", "importe"]],
  ])("%s, vista %s: ofrece %j", (ruta, vista, claves) => {
    expect(pageGlobalFilterKeys(ruta, vista)).toEqual(claves);
  });

  it.each([
    ["/detalle", undefined, ["procedimiento", "provincia", "importe_max"]],
    ["/mi-pipeline", "renovaciones", ["procedimiento", "provincia", "importe_max"]],
    ["/mi-pipeline", undefined, []],
    ["/mercado", "geografia", []],
    ["/mercado", undefined, []],
    ["/radar", undefined, []],
  ])("%s, vista %s: los opcionales que aplica son %j", (ruta, vista, claves) => {
    expect(pageOptInFilterKeys(ruta, vista)).toEqual(claves);
  });
});
