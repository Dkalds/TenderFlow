/**
 * La tipografía de la aplicación: Archivo ancha es la `--font-display` de todas
 * las superficies y se declara una sola vez (`lib/tipografia.ts`), desde el fichero
 * recortado del repo. Una segunda copia serían dos descargas y dos nombres de familia.
 *
 * `next/font` solo funciona dentro del compilador de Next: aquí se sustituye por
 * un cargador que apunta con qué opciones se le llamó.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import RootLayout from "../layout";

const llamadas = vi.hoisted((): [familia: string, opciones: Record<string, unknown>][] => []);

vi.mock("next/font/google", () => {
  const cargador = (familia: string) => (opciones: Record<string, unknown>) => {
    llamadas.push([familia, opciones]);
    return { className: `fuente-${familia}`, variable: `variable-${familia}`, style: { fontFamily: familia } };
  };
  return { Geist: cargador("Geist"), Geist_Mono: cargador("Geist_Mono") };
});
vi.mock("next/font/local", () => ({
  default: (opciones: Record<string, unknown>) => {
    llamadas.push(["Archivo", opciones]);
    return { className: "fuente-Archivo", variable: "variable-Archivo", style: { fontFamily: "Archivo" } };
  },
}));
vi.mock("@vercel/speed-insights/next", () => ({ SpeedInsights: () => null }));
vi.mock("@vercel/analytics/next", () => ({ Analytics: () => null }));
vi.mock("@/components/client-error-listener", () => ({ ClientErrorListener: () => null }));

describe("tipografía de la aplicación", () => {
  it("declara cada familia una sola vez, con las variables que lee globals.css", () => {
    expect(llamadas).toHaveLength(3);
    expect(Object.fromEntries(llamadas)).toMatchObject({
      // Los titulares, con los pesos de la escala.
      Archivo: {
        variable: "--font-display",
        src: "../assets/fonts/archivo-ancha-latin.woff2",
        weight: "500 700",
      },
      Geist: { variable: "--font-geist-sans" },
      // La mono no es primer render crítico: no compite con el preload del h1.
      Geist_Mono: { variable: "--font-geist-mono", preload: false },
    });
  });

  it("pone las tres variables en <html>, para toda la aplicación", () => {
    const html = renderToStaticMarkup(
      <RootLayout>
        <p>contenido</p>
      </RootLayout>,
    );
    const clase = /<html[^>]*\sclass="([^"]*)"/.exec(html)?.[1] ?? "";
    expect(clase.split(" ").sort()).toEqual(["variable-Archivo", "variable-Geist", "variable-Geist_Mono"]);
    expect(html).toContain('lang="es"');
  });

  it("la superficie pública no declara su propia fuente de titulares", () => {
    const layoutPublico = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../(publico)/layout.tsx");
    expect(readFileSync(layoutPublico, "utf8")).not.toMatch(/from\s+["']next\/font/);
  });
});
