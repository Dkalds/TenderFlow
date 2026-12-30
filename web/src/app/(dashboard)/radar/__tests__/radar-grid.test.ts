import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { RAIL_WIDTH } from "@/components/layout/console-rail";
import { OCULTO_SI_ESTRECHA, RADAR_GRID } from "../_components/radar-shared";
import { MQ_INSPECTOR_ANCLADO, MQ_INSPECTOR_SHEET, MQ_TABLA_RADAR } from "../_hooks/use-media-query";

/**
 * Presupuesto de la columna de acciones y del ancho de la tabla. jsdom no mide:
 * la medida real vive en `e2e/responsive.spec.ts`; esto fija la aritmética.
 *
 * Botón de icono 26 px (`lg:w-6.5`), hueco 6 (`lg:gap-1.5`), «Abrir» ~47 px.
 */
const acciones = (iconos: number) => iconos * 26 + 47 + iconos * 6;

/** `lg:gap-3` entre columnas y `lg:px-3.5` a cada lado de la fila. */
const HUECO_COLUMNAS = 12;
const MARGEN_FILA = 2 * 14;
/** La barra de la lista, con sus 24 filas (`::-webkit-scrollbar` de `globals.css`). */
const BARRA_SCROLL = 10;
/** Lo mínimo para el título (`1fr`): unos 17 caracteres; entero lo repite el inspector. */
const TITULO_MINIMO = 120;
/** La columna del inspector anclado (`w-[432px]` en radar-inspector-panel.tsx), desde `xl`. */
const INSPECTOR_ANCLADO = 432;

function columnas(prefijo: "lg" | "xl"): string[] {
  const m = RADAR_GRID.match(new RegExp(`(?:^|\\s)${prefijo}:grid-cols-\\[([^\\]]+)\\]`));
  if (!m) throw new Error(`RADAR_GRID no declara ${prefijo}:grid-cols`);
  return m[1].split("_");
}

const px = (col: string) => Number(col.replace(/px$/, ""));
const anchoSinTitulo = (cols: string[]) =>
  cols.filter((c) => c.endsWith("px")).reduce((suma, c) => suma + px(c), 0) +
  (cols.length - 1) * HUECO_COLUMNAS +
  MARGEN_FILA +
  BARRA_SCROLL;

/** El valor de `min-width` de una media query, tal cual (`64rem`). */
const minWidth = (query: string) => /min-width:\s*([^)]+)\)/.exec(query)![1].trim();
const aPx = (valor: string) => Number.parseFloat(valor) * (valor.endsWith("rem") ? 16 : 1);

/** Los breakpoints que Tailwind v4 genera (`--breakpoint-md: 48rem`…). */
function breakpointDeTailwind(nombre: "md" | "lg" | "xl"): string {
  const tema = readFileSync(join(process.cwd(), "node_modules/tailwindcss/theme.css"), "utf8");
  const m = new RegExp(`--breakpoint-${nombre}:\\s*([^;]+);`).exec(tema);
  if (!m) throw new Error(`tailwindcss/theme.css no declara --breakpoint-${nombre}`);
  return m[1].trim();
}

describe("RADAR_GRID", () => {
  it.each([
    ["lg", 3], // con «Ver ficha», que en `xl` desaparece
    ["xl", 2],
  ] as const)("en %s la columna de acciones aloja «Abrir» y %i iconos", (prefijo, iconos) => {
    expect(px(columnas(prefijo).at(-1)!)).toBeGreaterThanOrEqual(acciones(iconos));
  });

  it("desde xl la rejilla es la de lg sin la columna de Tecnología", () => {
    const lg = columnas("lg");
    const xl = columnas("xl");
    expect(xl).toHaveLength(lg.length - 1);
    expect(lg[1]).toBe("1fr");
    expect(xl[1]).toBe("1fr");
  });

  it.each([
    ["xl", "el rail y el inspector anclado", MQ_INSPECTOR_ANCLADO, INSPECTOR_ANCLADO],
    ["lg", "el rail", MQ_TABLA_RADAR, 0],
  ] as const)("donde empieza %s, con %s, al título le queda sitio", (prefijo, _con, query, inspector) => {
    const disponible = aPx(minWidth(query)) - RAIL_WIDTH - inspector;
    expect(disponible - anchoSinTitulo(columnas(prefijo))).toBeGreaterThanOrEqual(TITULO_MINIMO);
  });

  it("a 1280, con la ficha del expediente al lado, cede Órgano y al título le queda sitio", () => {
    // La ficha flotante mide `40vw` ahí (`ficha-flotante.tsx`): más que el inspector.
    const [, umbral, estrecha] = /xl:@max-\[([\d.]+rem)\]\/radar:grid-cols-\[([^\]]+)\]/.exec(RADAR_GRID)!;
    const ancho = aPx(minWidth(MQ_INSPECTOR_ANCLADO));
    const conFicha = ancho * 0.6 - RAIL_WIDTH;
    expect(conFicha).toBeLessThan(aPx(umbral));
    expect(conFicha - anchoSinTitulo(estrecha.split("_"))).toBeGreaterThanOrEqual(TITULO_MINIMO);
    // Con el inspector sigue entera, y por encima del umbral también cabe.
    expect(ancho - RAIL_WIDTH - INSPECTOR_ANCLADO).toBeGreaterThan(aPx(umbral));
    expect(aPx(umbral) - anchoSinTitulo(columnas("xl"))).toBeGreaterThanOrEqual(TITULO_MINIMO);
    expect(OCULTO_SI_ESTRECHA).toContain(`@max-[${umbral}]/radar`);
  });

  it("a 768 px no cabría: por eso ahí va la ficha y la rejilla no tiene `md:`", () => {
    expect(RADAR_GRID).not.toMatch(/(?:^|\s)md:/);
    expect(anchoSinTitulo(columnas("lg"))).toBeGreaterThan(768 - RAIL_WIDTH);
  });
});

// De los umbrales de JS sale el `inert` de las acciones ocultas; de los de
// Tailwind, lo que se pinta. En otro valor o en otra unidad (el rem sigue la letra
// del navegador) quedarían acciones visibles `inert`, u ocultas pero enfocables.
it.each([
  ["la tabla empieza", MQ_TABLA_RADAR, "lg"],
  ["el inspector pasa a `Sheet`", MQ_INSPECTOR_SHEET, "md"],
  ["el inspector se ancla", MQ_INSPECTOR_ANCLADO, "xl"],
] as const)("%s en el mismo umbral que Tailwind (%s → %s)", (_que, query, nombre) => {
  expect(minWidth(query)).toBe(breakpointDeTailwind(nombre));
});
