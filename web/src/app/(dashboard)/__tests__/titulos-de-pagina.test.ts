import { describe, expect, it } from "vitest";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { legacyRedirects } from "@/lib/space-views";

/**
 * Toda ruta del dashboard tiene título de documento (WCAG 2.2 §2.4.2, nivel A),
 * que se declara en su `layout.tsx`. Se recorre el árbol y no una tabla: una
 * ruta nueva sin título falla el día que se crea, aunque nadie la registre.
 */

const RAIZ = join(__dirname, "..");

function rutasConPagina(dir = RAIZ, relativa = ""): string[] {
  return readdirSync(dir, { withFileTypes: true })
    .filter((entrada) => entrada.isDirectory() && !entrada.name.startsWith("_"))
    .flatMap(({ name }) => {
      const completa = join(dir, name);
      const ruta = `${relativa}/${name}`;
      return [...(existsSync(join(completa, "page.tsx")) ? [ruta] : []), ...rutasConPagina(completa, ruta)];
    });
}

describe("títulos de documento del dashboard", () => {
  const rutas = rutasConPagina();
  const redirigidas = legacyRedirects().map((r) => r.source);

  // También es el suelo del recorrido: vacío, los casos de abajo no dirían nada.
  it.each(CONSOLE_SPACES.map((espacio) => espacio.slug))("el espacio /%s existe como ruta", (slug) => {
    expect(rutas).toContain(`/${slug}`);
  });

  it.each(rutas)("%s declara su título", (ruta) => {
    // Estático (`title: "…"`) o derivado de los params (`generateMetadata`).
    expect(readFileSync(join(RAIZ, ruta, "layout.tsx"), "utf8")).toMatch(/title\s*:|generateMetadata/);
  });

  it.each(rutas)("%s es alcanzable: un `page.tsx` bajo un 308 se compila y no se ejecuta jamás", (ruta) => {
    expect(redirigidas).not.toContain(ruta);
  });
});
