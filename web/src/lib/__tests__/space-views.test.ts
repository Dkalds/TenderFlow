import { describe, it, expect } from "vitest";
import {
  BUILT_SPACE_ROUTES,
  ESPACIOS_ABSORBIDOS,
  SPACE_VIEWS,
  legacyRedirects,
  redirectsDeEspaciosAbsorbidos,
  SUBRUTAS_MOVIDAS,
  VISTAS_FUSIONADAS,
  VISTAS_MUDADAS,
} from "@/lib/space-views";

const espacios = Object.entries(SPACE_VIEWS);
const clavesDe = (slug: string) => (SPACE_VIEWS[slug] ?? []).map((view) => view.key);
/** El espacio de una ruta: `/mercado?vista=cpv` → `mercado`. */
const espacioDe = (ruta: string) => ruta.split(/[/?]/)[1];
const repetidos = (valores: readonly unknown[]) => valores.filter((valor, i) => valores.indexOf(valor) !== i);

describe("SPACE_VIEWS", () => {
  it("cubre los espacios multivista, con sus vistas en orden", () => {
    // El contrato de qué vistas tiene cada espacio es este test.
    expect(Object.fromEntries(espacios.map(([slug]) => [slug, clavesDe(slug)]))).toEqual({
      mercado: ["tiempo", "cpv", "calendario", "geografia", "tecnologias", "organos"],
      competencia: ["competidores", "utes", "empresas", "revision"],
      oportunidades: ["tablero", "cartera", "rendimiento"],
      "mi-pipeline": ["agenda", "renovaciones"],
      // Con una sola vista no hay pestañas: «Todos los órganos» es un enlace.
      cuentas: ["seguidas"],
      direccion: ["resultado", "carga", "detalle"],
      ajustes: ["cuenta", "seguridad", "notificaciones", "claves", "privacidad"],
      ops: ["observabilidad", "ejecuciones", "calidad", "etiquetado", "administracion"],
    });
    expect(SPACE_VIEWS["mi-pipeline"].map((view) => view.label)).toEqual(["Pendiente", "Renovaciones"]);
  });

  it.each(["cuentas", "direccion", "oportunidades"])("%s no absorbe rutas heredadas", (slug) => {
    expect(SPACE_VIEWS[slug].filter((view) => view.from)).toEqual([]);
  });

  it.each(espacios)("%s es un espacio construido, con claves únicas y etiquetas", (slug, views) => {
    // Si no estuviera construido, sus rutas heredadas quedarían sin redirect.
    expect(BUILT_SPACE_ROUTES).toContain(slug);
    expect(repetidos(clavesDe(slug))).toEqual([]);
    for (const view of views) {
      expect(view.key).toMatch(/^[a-z0-9-]+$/);
      expect(view.label).not.toBe("");
    }
  });
});

describe("ESPACIOS_ABSORBIDOS", () => {
  it("la cola de revisión no tiene ruta heredada, y su enlace de siempre sigue llegando", () => {
    // Next deja que el `?vista=` del destino pise el de la petición: sin un
    // redirect condicionado, `/empresas?vista=revision` caería en el maestro.
    expect(SPACE_VIEWS.competencia.find((view) => view.key === "revision")?.from).toBeUndefined();
    expect(redirectsDeEspaciosAbsorbidos()).toEqual([
      {
        source: "/empresas",
        has: [{ type: "query", key: "vista", value: "maestro" }],
        destination: "/competencia?vista=empresas",
      },
      {
        source: "/empresas",
        has: [{ type: "query", key: "vista", value: "revision" }],
        destination: "/competencia?vista=revision",
      },
    ]);
  });

  it.each(ESPACIOS_ABSORBIDOS)("las vistas de $slug acaban en vistas vivas de $en", ({ slug, en, vistas }) => {
    expect(BUILT_SPACE_ROUTES).not.toContain(slug);
    expect(BUILT_SPACE_ROUTES).toContain(en);
    expect(clavesDe(en)).toEqual(expect.arrayContaining(Object.values(vistas)));
    // Y la ruta sin `?vista=` también entra, por el `from` de una vista.
    expect(SPACE_VIEWS[en].some((view) => view.from === slug)).toBe(true);
  });
});

describe("VISTAS_FUSIONADAS", () => {
  it.each(Object.entries(VISTAS_FUSIONADAS).flatMap(([slug, vistas]) => vistas.map((vista) => ({ slug, ...vista }))))(
    "$slug: «$key» se funde en una vista viva, y ya no lo es",
    ({ slug, key, en }) => {
      expect(clavesDe(slug)).toContain(en);
      expect(clavesDe(slug)).not.toContain(key);
    },
  );
});

describe("BUILT_SPACE_ROUTES", () => {
  it("declara los espacios sin repetir y sin barra inicial", () => {
    expect(repetidos(BUILT_SPACE_ROUTES)).toEqual([]);
    expect(BUILT_SPACE_ROUTES.filter((slug) => slug.startsWith("/"))).toEqual([]);
  });
});

describe("legacyRedirects", () => {
  const redirects = legacyRedirects();

  it("emite un redirect por ruta absorbida, y ninguna la absorben dos vistas", () => {
    const absorbidas = [...Object.values(SPACE_VIEWS), ...Object.values(VISTAS_FUSIONADAS)]
      .flat()
      .flatMap((view) => (view.from ? [`/${view.from}`] : []));
    expect(absorbidas.length).toBeGreaterThan(0);
    expect(repetidos(absorbidas)).toEqual([]);
    expect(redirects.map((redirect) => redirect.source).sort()).toEqual(absorbidas.sort());
  });

  it.each([
    ["/tendencias", "/mercado?vista=tiempo"],
    ["/renovaciones", "/mi-pipeline?vista=renovaciones"],
    ["/active-learning", "/ops?vista=etiquetado"],
    ["/pipeline-alertas", "/mi-pipeline?vista=agenda"],
    ["/empresas", "/competencia?vista=empresas"],
    // Lleva a exportar y borrar, que es lo que tenía, no a la pestaña «Cuenta».
    ["/mi-cuenta", "/ajustes?vista=privacidad"],
    // Vistas fusionadas: conservan su `?vista=`, que la página resuelve a su sección.
    ["/feature-flags", "/ops?vista=flags"],
    ["/webhooks", "/ops?vista=webhooks"],
  ])("%s lleva a %s", (source, destination) => {
    expect(redirects).toContainEqual({ source, destination });
  });

  it.each(redirects)("$source no se redirige a sí misma, y su espacio está construido", ({ source, destination }) => {
    expect(destination.split("?")[0]).not.toBe(source);
    expect(BUILT_SPACE_ROUTES).toContain(espacioDe(destination));
  });
});

describe("VISTAS_MUDADAS", () => {
  it("el enlace de Renovaciones de cuando vivía en Mercado abre la pestaña de la Agenda", () => {
    expect(VISTAS_MUDADAS).toEqual([
      {
        source: "/mercado",
        has: [{ type: "query", key: "vista", value: "renovaciones" }],
        destination: "/mi-pipeline?vista=renovaciones",
      },
    ]);
  });

  it.each(VISTAS_MUDADAS)("$destination existe, y no vuelve a su punto de partida", ({ source, has, destination }) => {
    const vista = new URLSearchParams(destination.split("?")[1]).get("vista");
    expect(clavesDe(espacioDe(destination))).toContain(vista);
    // Ya no es una vista del espacio de origen, o el redirect taparía una pantalla viva.
    expect(clavesDe(espacioDe(source))).not.toContain(has?.[0].value);
    // Ni aquí ni en las rutas heredadas sale nada desde el destino.
    const origenes = [...VISTAS_MUDADAS, ...legacyRedirects(), ...redirectsDeEspaciosAbsorbidos()].map((r) => r.source);
    expect(origenes).not.toContain(destination.split("?")[0]);
  });
});

describe("SUBRUTAS_MOVIDAS", () => {
  it("la ficha de empresa antigua lleva a la nueva con su id", () => {
    // La query (`ids`, ámbito) la arrastra Next.
    expect(SUBRUTAS_MOVIDAS).toContainEqual({
      source: "/competidores/empresa/:empresaId",
      destination: "/competencia/empresa/:empresaId",
    });
  });

  it("la actividad que estuvo en Dirección lleva a la de Equipo, y las demás vistas se quedan", () => {
    expect(SUBRUTAS_MOVIDAS.filter(({ source }) => source === "/direccion")).toEqual([
      {
        source: "/direccion",
        has: [{ type: "query", key: "vista", value: "actividad" }],
        destination: "/equipo?tab=actividad",
      },
    ]);
  });

  it.each(SUBRUTAS_MOVIDAS)("$source no pisa un redirect de vista y va a un espacio construido", (subruta) => {
    expect(legacyRedirects().map((redirect) => redirect.source)).not.toContain(subruta.source);
    expect(BUILT_SPACE_ROUTES).toContain(espacioDe(subruta.destination));
  });
});
