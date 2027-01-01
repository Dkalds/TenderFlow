import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import { proxy } from "@/proxy";
import robots from "@/app/robots";
import { destinoPaginaInterna, esRutaPaginacionInterna } from "@/lib/paginacion-hubs";
import {
  PAGINAS_PUBLICAS,
  esPaginaPrerenderizada,
  esPaginaPublica,
  paginasDeSitemap,
  rutasRastreables,
} from "@/lib/rutas-publicas";

/**
 * Estar en el grupo `(publico)` es una intención, no un hecho: una página que
 * nadie declare en `lib/rutas-publicas.ts` se despliega devolviendo un 307 a
 * `/login`. Aquí el árbol de ficheros es la fuente: se enumeran los `page.tsx`
 * reales y se exige que cada uno sea alcanzable sin sesión.
 */

/** Valor con el que se sustituye un segmento dinámico para poder pedir la URL. */
const EJEMPLOS: Record<string, string> = {
  "[ccaa]": "cataluna",
  "[slug]": "servicios-de-desarrollo",
  "[ref]": "EXP-2026-1",
  "[codigo]": "72000000",
  "[pagina]": "2",
  "[token]": "ejemplo-token",
};

interface PaginaEnDisco {
  ruta: string;
  fichero: string;
}

/** Rutas servibles del App Router, leídas del disco. Los grupos no aparecen en la URL. */
function rutasDePaginas(dir: string, prefijo = ""): PaginaEnDisco[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entrada) => {
    const completa = path.join(dir, entrada.name);
    if (entrada.name === "page.tsx") return [{ ruta: prefijo || "/", fichero: completa }];
    // `_components`, `__tests__`…: convención de Next para lo que no es una ruta.
    if (!entrada.isDirectory() || entrada.name.startsWith("_")) return [];
    const esGrupo = entrada.name.startsWith("(");
    return rutasDePaginas(completa, esGrupo ? prefijo : `${prefijo}/${EJEMPLOS[entrada.name] ?? entrada.name}`);
  });
}

const PAGINAS_EN_DISCO = rutasDePaginas(path.resolve(__dirname, "..", "app"));
// `(publico)` y `(publico-dinamico)`, su hermano para lo que lleva nonce.
const PUBLICAS = PAGINAS_EN_DISCO.filter((p) => p.fichero.includes("/(publico"));
// Las del árbol interno de paginación comparten grupo con los hubs, pero solo
// se alcanzan por el rewrite del proxy.
const SERVIDAS = PUBLICAS.filter((p) => !esRutaPaginacionInterna(p.ruta)).map((p) => p.ruta);
const INTERNAS = PUBLICAS.filter((p) => esRutaPaginacionInterna(p.ruta)).map((p) => p.ruta);

const responder = (ruta: string) => proxy(new NextRequest(new URL(`https://outvey.example${ruta}`)));

describe("el grupo (publico) es público de verdad", () => {
  it("encuentra las páginas en disco (sin ellas, los `it.each` pasarían vacíos)", () => {
    expect(SERVIDAS.length).toBeGreaterThanOrEqual(8);
    expect(INTERNAS.length).toBeGreaterThanOrEqual(3);
  });

  it.each(SERVIDAS)("%s está declarada pública y se sirve sin sesión", (ruta) => {
    expect(esPaginaPublica(ruta)).toBe(true);
    expect(responder(ruta).headers.get("location")).toBeNull();
  });
});

describe("cada página pública cuelga del layout que casa con su CSP", () => {
  // El de `(publico)` no puede leer el nonce sin sacar a todas del prerender, y sin
  // él la CSP de una página dinámica bloquea el script que pone el tema.
  it.each(PUBLICAS.filter((p) => !esRutaPaginacionInterna(p.ruta)))("$ruta", ({ ruta, fichero }) => {
    expect(fichero.includes("/(publico)/")).toBe(esPaginaPrerenderizada(ruta));
  });
});

describe("el árbol interno de paginación", () => {
  // Escritos a mano: si una ruta estática nueva junto a `[ccaa]` (como `organo`)
  // cae en el patrón del hub por comunidad, esta lista deja de coincidir en vez
  // de que esa página responda 404 con `?p=2`.
  const HUBS_QUE_PAGINAN = ["/cpv/72000000", "/licitaciones/cataluna", "/licitaciones/organo/servicios-de-desarrollo"];
  const internaDe = (ruta: string) => destinoPaginaInterna(ruta, new URLSearchParams("p=2"));

  it("el proxy pagina exactamente los tres hubs, y cada uno tiene su página interna, sin huérfanas", () => {
    expect(SERVIDAS.filter(internaDe).sort()).toEqual(HUBS_QUE_PAGINAN);
    expect(HUBS_QUE_PAGINAN.map(internaDe).sort()).toEqual([...INTERNAS].sort());
  });

  it.each(INTERNAS)("%s no se sirve por su propia URL, ni se rastrea ni se anuncia", (ruta) => {
    const respuesta = responder(ruta);
    expect(respuesta.status).toBe(404);
    expect(respuesta.headers.get("location")).toBeNull();
    expect(esPaginaPublica(ruta)).toBe(false);
    // `Allow:` casa por prefijo; `/$` solo la portada.
    expect(rutasRastreables().filter((allow) => allow !== "/$" && ruta.startsWith(allow))).toEqual([]);
    expect(paginasDeSitemap().some((p) => esRutaPaginacionInterna(p.ruta))).toBe(false);
  });
});

/** El código sin comentarios: citar una API en uno no es usarla. */
function codigoDe(fichero: string): string {
  return readFileSync(fichero, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:])\/\/.*$/gm, "$1");
}

describe("lo prerenderizado se puede cachear de verdad", () => {
  // En Next leer `searchParams` o `next/headers` obliga a renderizar en
  // dinámico, y una ruta dinámica sin `generateStaticParams` también;
  // `revalidate` no avisa de nada. Sin build no hay `prerender-manifest` que
  // mirar, así que se lee el fuente.
  const CACHEABLES = PUBLICAS.filter((p) => esPaginaPrerenderizada(p.ruta) || esRutaPaginacionInterna(p.ruta));

  it("encuentra las páginas que comprobar", () => {
    expect(CACHEABLES.length).toBeGreaterThanOrEqual(12);
  });

  it.each(CACHEABLES)("$ruta no lee la query ni las cabeceras, y si es dinámica declara su ISR", ({ fichero }) => {
    const codigo = codigoDe(fichero);
    expect(codigo).not.toMatch(/\bsearchParams\b/);
    expect(codigo).not.toMatch(/from\s+["']next\/headers["']/);
    if (fichero.includes("[")) {
      expect(codigo).toMatch(/export\s+(?:async\s+)?function\s+generateStaticParams\b/);
      expect(codigo).toMatch(/export\s+const\s+revalidate\s*=\s*3600\b/);
    }
  });
});

describe("la lista, robots y el sitemap no divergen", () => {
  it.each(PAGINAS_PUBLICAS.map((p) => [p.ruta, p.coincidencia]))(
    "%s, declarada %s, corresponde a una página que existe",
    (declarada, coincidencia) => {
      const existe = PAGINAS_EN_DISCO.some(({ ruta }) =>
        coincidencia === "exacta" ? ruta === declarada : ruta.startsWith(declarada),
      );
      expect(existe).toBe(true);
    },
  );

  it.each(["/cpvfoo", "/licitacionesx", "/loginfalso", "/aviso-legal-falso"])(
    "%s no se cuela como pública por empezar igual que un prefijo",
    (ruta) => {
      expect(esPaginaPublica(ruta)).toBe(false);
    },
  );

  it("robots permite todo lo rastreable, con la portada anclada para no abrir el dashboard", () => {
    const { rules } = robots();
    expect(Array.isArray(rules) ? [] : rules.allow).toEqual(rutasRastreables());
    // `Allow: /` anularía el `Disallow: /`.
    expect(rutasRastreables()).toContain("/$");
    expect(rutasRastreables()).not.toContain("/");
  });

  it("el sitemap anuncia las páginas de confianza y nada que robots bloquee", () => {
    const anunciadas = paginasDeSitemap().map((p) => p.ruta);
    expect(anunciadas).toEqual(expect.arrayContaining(["/cobertura", "/metodologia", "/seguridad"]));
    expect(rutasRastreables()).toEqual(expect.arrayContaining(anunciadas.map((r) => (r === "/" ? "/$" : r))));
  });
});
