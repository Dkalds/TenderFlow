/**
 * Las vistas de Mercado viven en `_components/<x>-view.tsx` y las monta una sola
 * entrada. Consolidar no elimina nada: la ruta absorbida sigue llevando a su vista
 * por el redirect, y ningún `page.tsx` importa otro.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, it, expect } from "vitest";

import { SPACE_VIEWS, VISTAS_FUSIONADAS, legacyRedirects } from "@/lib/space-views";

import { metadata as mercadoMeta } from "../layout";

const MERCADO_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DASHBOARD_DIR = path.resolve(MERCADO_DIR, "..");
const APP_DIR = path.resolve(DASHBOARD_DIR, "..");

const read = (...segments: string[]): string => readFileSync(path.join(...segments), "utf8");
const redirects = new Map(legacyRedirects().map((r) => [r.source, r.destination]));

describe("vistas de Mercado", () => {
  it.each([
    ["tendencias", "tiempo"],
    ["tendencias-cpv", "cpv"],
    ["calendario", "calendario"],
    ["geografia", "geografia"],
    ["tecnologias", "tecnologias"],
    ["organos", "organos"],
    ["renovaciones", "renovaciones"],
  ])("/%s se monta desde _components y su 308 lleva a ?vista=%s", (ruta, vista) => {
    expect(read(MERCADO_DIR, "page.tsx")).toContain(`./_components/${ruta}-view`);
    expect(existsSync(path.join(MERCADO_DIR, "_components", `${ruta}-view.tsx`))).toBe(true);
    // El redirect es lo que mantiene vivo un marcador de `/geografia`…
    expect(redirects.get(`/${ruta}`)).toBe(`/mercado?vista=${vista}`);
    // …y gana siempre: un `page.tsx` a su sombra se compilaría sin ejecutarse nunca.
    expect(existsSync(path.join(DASHBOARD_DIR, ruta))).toBe(false);
  });

  it("cada vista del espacio declara la ruta que absorbe", () => {
    expect(SPACE_VIEWS.mercado.filter((view) => view.from === undefined)).toEqual([]);
  });

  it("las rutas de las vistas retiradas siguen entrando, y su ancla existe", () => {
    expect(redirects.get("/clusters")).toBe("/mercado?vista=clusters");
    expect(redirects.get("/proyectos-modulos")).toBe("/mercado?vista=proyectos");
    const { ancla } = VISTAS_FUSIONADAS.mercado.find((vista) => vista.key === "proyectos")!;
    expect(read(MERCADO_DIR, "_components", "tecnologias-modulos-sap.tsx")).toContain(`id="${ancla}"`);
  });

  it("el espacio tiene título de documento propio (WCAG 2.2 §2.4.2)", () => {
    expect(mercadoMeta.title).toBe("Mercado");
  });
});

// Montado a mano, un `page.tsx` no recibe `params` ni `searchParams`: es boundary de
// ruta o componente, no las dos cosas. Cubre `from ".../page"` y el `import(".../page")`
// de `next/dynamic`.
it("ningún page.tsx de app/ importa otro page.tsx", () => {
  const paginas = readdirSync(APP_DIR, { recursive: true, encoding: "utf8" }).filter(
    (fichero) => path.basename(fichero) === "page.tsx",
  );
  expect(paginas.length).toBeGreaterThan(0);
  const ofensores = paginas.filter((pagina) => /(from\s+|import\()["'][^"']*\/page["']/.test(read(APP_DIR, pagina)));

  expect(ofensores).toEqual([]);
});
