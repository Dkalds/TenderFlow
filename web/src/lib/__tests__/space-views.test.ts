import { describe, it, expect } from "vitest";
import {
  BUILT_SPACE_ROUTES,
  ESPACIOS_ABSORBIDOS,
  SPACE_VIEWS,
  legacyRedirects,
  redirectsDeEspaciosAbsorbidos,
  SUBRUTAS_MOVIDAS,
  VISTAS_FUSIONADAS,
  type SpaceView,
} from "@/lib/space-views";

const allViews = (): [string, SpaceView][] =>
  Object.entries(SPACE_VIEWS).flatMap(([slug, views]) => views.map((view) => [slug, view] as [string, SpaceView]));

describe("SPACE_VIEWS", () => {
  it("cubre los espacios multivista con su recuento", () => {
    // El contrato de qué vistas tiene cada espacio es este test. `ajustes` entró con
    // C7.5; de sus cinco vistas solo `privacidad` absorbe una ruta heredada
    // (`/mi-cuenta`), y `sesiones` es una sección de `seguridad` desde 2026-12.
    //
    // Reestructura 2026-09-20 («un espacio, una pregunta»): `mi-pipeline` se
    // queda con la agenda; su embudo y su cartera son las vistas `rendimiento`
    // y `cartera` de `oportunidades` (que entra en la tabla con el tablero
    // como entrada), y su horizonte es la última vista de `mercado`,
    // `renovaciones`, que absorbe `/renovaciones`. `direccion` pierde el
    // `embudo` vacío que sólo devolvía a Mi Pipeline.
    //
    // 2026-12-28: Mercado pasa de nueve vistas a siete (fuera Clusters y
    // Proyectos y módulos; siguen entrando: ver `VISTAS_FUSIONADAS`).
    expect(Object.keys(SPACE_VIEWS).sort()).toEqual([
      "ajustes",
      "competencia",
      "cuentas",
      "direccion",
      "mercado",
      "mi-pipeline",
      "oportunidades",
      "ops",
    ]);
    expect(SPACE_VIEWS.mercado.map((view) => view.key)).toEqual([
      "tiempo",
      "cpv",
      "calendario",
      "geografia",
      "tecnologias",
      "organos",
      "renovaciones",
    ]);
    // 2026-10: Empresas deja de ser espacio y sus dos vistas pasan a
    // Competencia, detrás de las dos de siempre.
    expect(SPACE_VIEWS.competencia.map((view) => view.key)).toEqual(["competidores", "utes", "empresas", "revision"]);
    expect(SPACE_VIEWS.oportunidades.map((view) => view.key)).toEqual(["tablero", "cartera", "rendimiento"]);
    expect(SPACE_VIEWS["mi-pipeline"].map((view) => view.key)).toEqual(["agenda"]);
    // Reagrupación 2026-10: Ops pasa de seis vistas a cinco. Entra
    // `ejecuciones` y `flags` y `webhooks` se funden en `administracion`
    // (siguen entrando: ver `VISTAS_FUSIONADAS`).
    expect(SPACE_VIEWS.ops.map((view) => view.key)).toEqual([
      "observabilidad",
      "ejecuciones",
      "calidad",
      "etiquetado",
      "administracion",
    ]);
    // Con una sola vista no hay pestañas: «Todos los órganos» es un enlace.
    expect(SPACE_VIEWS.cuentas.map((view) => view.key)).toEqual(["seguidas"]);
    expect(SPACE_VIEWS.direccion.map((view) => view.key)).toEqual(["resultado", "carga", "actividad"]);
    expect(SPACE_VIEWS.ajustes.map((view) => view.key)).toEqual([
      "cuenta",
      "seguridad",
      "notificaciones",
      "claves",
      "privacidad",
    ]);
  });

  it("las renovaciones viven en Mercado y absorben su ruta heredada", () => {
    // Es el único movimiento de la reestructura que cambia un redirect: antes
    // `/renovaciones` llevaba a `/mi-pipeline?vista=horizonte`.
    expect(SPACE_VIEWS.mercado.at(-1)).toEqual({
      key: "renovaciones",
      label: "Renovaciones",
      from: "renovaciones",
    });
    expect(SPACE_VIEWS["mi-pipeline"].some((view) => view.from === "renovaciones")).toBe(false);
  });

  it("los espacios que no consolidan nada no declaran rutas heredadas", () => {
    // `cuentas` y `direccion` son espacios nuevos del plan de funcionalidades
    // 2026-09, y las tres vistas de `oportunidades` siempre fueron vistas de un
    // espacio. Entran en la tabla para ser direccionables (`?vista=`), no para
    // absorber nada, y por eso el recuento de rutas heredadas de abajo no sube.
    for (const slug of ["cuentas", "direccion", "oportunidades"]) {
      expect(
        SPACE_VIEWS[slug].every((view) => view.from === undefined),
        `${slug} no debería absorber rutas`,
      ).toBe(true);
    }
  });

  it("absorbe cada ruta heredada una sola vez", () => {
    // El total se **deriva** de la tabla en vez de fijarse a mano: un número
    // literal aquí obliga a tocar el test en cada espacio nuevo y no dice nada
    // que la propia tabla no diga. Lo que sí hay que sostener es que dos
    // espacios no se peleen por la misma ruta heredada, porque el redirect que
    // ganara sería el del orden de declaración — invisible hasta producción.
    const origenes = allViews()
      .map(([, view]) => view.from)
      .filter(Boolean);
    expect(origenes.length).toBeGreaterThan(0);
    expect(new Set(origenes).size).toBe(origenes.length);
  });

  it("da a cada vista una clave única dentro de su espacio y una etiqueta", () => {
    for (const [slug, views] of Object.entries(SPACE_VIEWS)) {
      const keys = views.map((view) => view.key);
      expect(new Set(keys).size, `claves repetidas en ${slug}`).toBe(keys.length);
      for (const view of views) {
        expect(view.key).toMatch(/^[a-z0-9-]+$/);
        expect(view.label.length).toBeGreaterThan(0);
      }
    }
  });
});

describe("Empresas, vista de Competencia", () => {
  it("la ruta del espacio retirado entra en su vista de Competencia", () => {
    // Identidad (maestro y alias) y rendimiento eran dos espacios para la misma
    // empresa. `/empresas` deja de ser espacio pero no deja de entrar.
    expect(BUILT_SPACE_ROUTES).not.toContain("empresas");
    expect(legacyRedirects()).toContainEqual({
      source: "/empresas",
      destination: "/competencia?vista=empresas",
    });
  });

  it("la cola de revisión no se queda sin vista propia ni sin su enlace de siempre", () => {
    // `/empresas?vista=revision` es lo que se pegaba en un mensaje cuando había
    // coincidencias que resolver. Next deja que el `?vista=` del destino pise el
    // de la petición, así que sin un redirect condicionado ese enlace caería en
    // el maestro.
    expect(SPACE_VIEWS.competencia.find((view) => view.key === "revision")?.from).toBeUndefined();
    expect(redirectsDeEspaciosAbsorbidos()).toContainEqual({
      source: "/empresas",
      has: [{ type: "query", key: "vista", value: "revision" }],
      destination: "/competencia?vista=revision",
    });
    expect(redirectsDeEspaciosAbsorbidos()).toContainEqual({
      source: "/empresas",
      has: [{ type: "query", key: "vista", value: "maestro" }],
      destination: "/competencia?vista=empresas",
    });
  });

  it("cada vista vieja de un espacio absorbido acaba en una vista viva del que lo absorbe", () => {
    for (const absorbido of ESPACIOS_ABSORBIDOS) {
      expect(BUILT_SPACE_ROUTES, absorbido.slug).not.toContain(absorbido.slug);
      expect(BUILT_SPACE_ROUTES).toContain(absorbido.en);
      const vivas = (SPACE_VIEWS[absorbido.en] ?? []).map((view) => view.key);
      for (const destino of Object.values(absorbido.vistas)) {
        expect(vivas, `${absorbido.slug} → ${absorbido.en}?vista=${destino}`).toContain(destino);
      }
      // Y la ruta sin `?vista=` también entra, por el `from` de una vista.
      expect(SPACE_VIEWS[absorbido.en].some((view) => view.from === absorbido.slug)).toBe(true);
    }
  });
});

describe("VISTAS_FUSIONADAS", () => {
  it("fundir una vista no rompe su ruta heredada ni su `?vista=`", () => {
    // `/feature-flags` y `/webhooks` fueron vistas propias de Ops. Su redirect
    // sigue apuntando a su `?vista=` de siempre, que la página del espacio
    // resuelve: así el marcador viejo y el enlace pegado en un mensaje
    // aterrizan en la sección que buscaban, no en la vista por defecto.
    const redirects = legacyRedirects();
    expect(redirects).toContainEqual({
      source: "/feature-flags",
      destination: "/ops?vista=flags",
    });
    expect(redirects).toContainEqual({ source: "/webhooks", destination: "/ops?vista=webhooks" });
  });

  it("cada vista fusionada acaba en una vista que existe, y no pisa a ninguna viva", () => {
    for (const [slug, vistas] of Object.entries(VISTAS_FUSIONADAS)) {
      const vivas = (SPACE_VIEWS[slug] ?? []).map((view) => view.key);
      for (const vista of vistas) {
        expect(vivas, `${slug}: «${vista.key}» se funde en una vista inexistente`).toContain(vista.en);
        expect(vivas, `${slug}: «${vista.key}» sigue siendo una vista viva`).not.toContain(vista.key);
      }
    }
  });
});

describe("BUILT_SPACE_ROUTES", () => {
  it("declara los espacios sin repetir y sin barra inicial", () => {
    expect(new Set(BUILT_SPACE_ROUTES).size).toBe(BUILT_SPACE_ROUTES.length);
    for (const slug of BUILT_SPACE_ROUTES) {
      expect(slug.startsWith("/")).toBe(false);
    }
  });

  it("incluye todo espacio que tenga vistas: si no, sus rutas quedarían sin redirect", () => {
    for (const slug of Object.keys(SPACE_VIEWS)) {
      expect(BUILT_SPACE_ROUTES).toContain(slug);
    }
  });
});

describe("legacyRedirects", () => {
  it("emite un redirect por ruta absorbida hacia su `?vista=`", () => {
    const redirects = legacyRedirects();
    // Derivado: uno por vista con `from` de un espacio ya construido, más uno
    // por vista fusionada que absorbía una ruta.
    const fusionadas = Object.entries(VISTAS_FUSIONADAS).flatMap(([slug, vistas]) =>
      BUILT_SPACE_ROUTES.includes(slug) ? vistas.filter((vista) => vista.from) : [],
    ).length;
    const esperados =
      allViews().filter(([slug, view]) => view.from && BUILT_SPACE_ROUTES.includes(slug)).length + fusionadas;
    expect(redirects).toHaveLength(esperados);
    expect(redirects).toContainEqual({
      source: "/tendencias",
      destination: "/mercado?vista=tiempo",
    });
    expect(redirects).toContainEqual({
      source: "/active-learning",
      destination: "/ops?vista=etiquetado",
    });
    // C7.5: `/mi-cuenta` sigue viva y lleva a exportar y borrar, que es lo que
    // tenía, no a la pestaña que hoy se llama «Cuenta».
    expect(redirects).toContainEqual({
      source: "/mi-cuenta",
      destination: "/ajustes?vista=privacidad",
    });
    // Reestructura 2026-09-20: `/pipeline-alertas` sigue entrando en la agenda
    // y `/renovaciones` cambia de destino —de Mi Pipeline a Mercado— sin dejar
    // de redirigir. Es el único redirect que la reestructura toca.
    expect(redirects).toContainEqual({
      source: "/pipeline-alertas",
      destination: "/mi-pipeline?vista=agenda",
    });
    expect(redirects).toContainEqual({
      source: "/renovaciones",
      destination: "/mercado?vista=renovaciones",
    });
  });

  it("no redirige una ruta sobre sí misma", () => {
    for (const { source, destination } of legacyRedirects()) {
      expect(destination.split("?")[0]).not.toBe(source);
    }
  });

  it("sale de cada origen a un único destino", () => {
    const sources = legacyRedirects().map((redirect) => redirect.source);
    expect(new Set(sources).size).toBe(sources.length);
  });

  it("sólo redirige espacios construidos", () => {
    // El filtro por `BUILT_SPACE_ROUTES` es lo que evita mandar una pantalla
    // viva a un 404 mientras su espacio no exista.
    for (const { destination } of legacyRedirects()) {
      const slug = destination.replace(/^\//, "").split("?")[0];
      expect(BUILT_SPACE_ROUTES).toContain(slug);
    }
  });
});

describe("SUBRUTAS_MOVIDAS", () => {
  it("la ficha de empresa antigua lleva a la nueva con su id", () => {
    // Marcadores y enlaces de fuera siguen apuntando a `/competidores/empresa/…`:
    // el parámetro viaja en el path y la query (`ids`, ámbito) la arrastra Next.
    expect(SUBRUTAS_MOVIDAS).toContainEqual({
      source: "/competidores/empresa/:empresaId",
      destination: "/competencia/empresa/:empresaId",
    });
  });

  it("no pisa ningún redirect de vista", () => {
    const vistas = new Set(legacyRedirects().map((redirect) => redirect.source));
    for (const { source } of SUBRUTAS_MOVIDAS) {
      expect(vistas.has(source)).toBe(false);
    }
  });

  it("cada destino cuelga de un espacio construido", () => {
    for (const { destination } of SUBRUTAS_MOVIDAS) {
      expect(BUILT_SPACE_ROUTES).toContain(destination.split("/")[1]);
    }
  });
});
