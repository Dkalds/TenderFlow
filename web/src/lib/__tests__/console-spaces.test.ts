import { describe, it, expect } from "vitest";
import {
  CONSOLE_GROUP_ORDER,
  CONSOLE_SPACES,
  type ConsoleSpace,
  findConsoleSpace,
  gestionaOrganizacion,
  GRUPOS_AL_PIE,
  isSpaceImplemented,
  isSpaceVisible,
  landingHref,
  ROLES_GESTION,
  routeSlug,
  spaceAbsorbing,
} from "@/lib/console-spaces";
import { legacyRedirects, SPACE_VIEWS, VISTAS_FUSIONADAS } from "@/lib/space-views";
import { ICONO_ESPACIO } from "@/lib/iconos";

const espacio = (key: string) => CONSOLE_SPACES.find((space) => space.key === key)!;
/** Las vistas que absorbieron una ruta heredada. */
const absorbidas = CONSOLE_SPACES.flatMap((space) => space.views ?? []).filter((view) => view.from);

describe("CONSOLE_SPACES", () => {
  // El rail pinta el nombre bajo el icono: dos iguales no se distinguirían.
  it.each(["key", "slug", "label", "icon"] as const)("cada espacio tiene su propio `%s`", (campo) => {
    expect(new Set(CONSOLE_SPACES.map((space) => space[campo])).size).toBe(CONSOLE_SPACES.length);
  });

  it("ninguna ruta heredada la reclaman dos vistas: ganaría el redirect declarado antes", () => {
    expect(new Set(absorbidas.map((view) => view.from)).size).toBe(absorbidas.length);
  });

  it("lo de cada día va arriba y lo que se configura, al pie", () => {
    const enElPie = CONSOLE_SPACES.filter((space) => GRUPOS_AL_PIE.has(space.group)).map((space) => space.key);
    expect(enElPie).toEqual(expect.arrayContaining(["mi-perfil", "ops"]));
    expect(enElPie).not.toContain("mi-pipeline");
    expect(enElPie).not.toContain("mi-watchlist");
    // El pie es la cola del orden: un grupo diario detrás quedaría pegado abajo.
    const primeroDelPie = CONSOLE_GROUP_ORDER.findIndex((group) => GRUPOS_AL_PIE.has(group));
    expect(CONSOLE_GROUP_ORDER.slice(primeroDelPie).every((group) => GRUPOS_AL_PIE.has(group))).toBe(true);
  });

  it.each(CONSOLE_SPACES.map((space) => [space.key, space] as const))(
    "%s lleva el icono del mapa y nombra el trabajo que resuelve, sin jerga",
    (key, space) => {
      expect(space.icon).toBe(ICONO_ESPACIO[key as keyof typeof ICONO_ESPACIO]);
      expect(space.label).not.toBe("");
      expect(space.description).not.toBe("");
      expect(space.description).not.toMatch(
        /backend|endpoint|servidor|corpus|sem[aá]ntic|tabla de|inspector|cortes|owner|admin\b|keyword|scoring/i,
      );
    },
  );

  it("los grupos usados son los del rail, y ninguno queda vacío: pintaría un separador suelto", () => {
    expect(new Set(CONSOLE_SPACES.map((space) => space.group))).toEqual(new Set(CONSOLE_GROUP_ORDER));
  });

  it("toma sus vistas de la tabla compartida con next.config.ts, sin copiarlas", () => {
    for (const [slug, views] of Object.entries(SPACE_VIEWS)) {
      expect(CONSOLE_SPACES.find((space) => space.slug === slug)?.views).toBe(views);
    }
  });

  it("Empresas no es un espacio: su maestro y su cola son vistas de Competencia", () => {
    expect(CONSOLE_SPACES.some((space) => space.key === "empresas")).toBe(false);
    const competencia = espacio("competencia");
    expect(competencia.views?.map((view) => view.key)).toEqual(["competidores", "utes", "empresas", "revision"]);
    // La paleta la sigue encontrando por sus términos de oficio.
    expect(competencia.terminos).toMatch(/maestro/);
    expect(competencia.terminos).toMatch(/alias/);
  });

  it("Ops es del administrador de la plataforma; Dirección, de quien gestiona la organización", () => {
    expect(espacio("ops").visibility).toBe("admin");
    expect(espacio("direccion").visibility).toBe("gestion");
  });
});

describe("isSpaceVisible", () => {
  const nadie = { isAdmin: false, gestionaOrganizacion: false };
  const plataforma = { isAdmin: true, gestionaOrganizacion: false };
  const gestora = { isAdmin: false, gestionaOrganizacion: true };

  it.each([
    [undefined, "cualquiera", nadie, true],
    ["core", "cualquiera", nadie, true],
    ["admin", "el administrador de la plataforma", plataforma, true],
    ["admin", "quien gestiona un equipo", gestora, false],
    ["admin", "cualquiera", nadie, false],
    ["gestion", "el administrador de la plataforma", plataforma, true],
    ["gestion", "quien gestiona un equipo", gestora, true],
    ["gestion", "cualquiera", nadie, false],
  ] satisfies [ConsoleSpace["visibility"], string, typeof nadie, boolean][])(
    "nivel %s, para %s",
    (visibility, _quien, acceso, visible) => {
      expect(isSpaceVisible({ ...CONSOLE_SPACES[0], visibility }, acceso)).toBe(visible);
    },
  );
});

describe("gestionaOrganizacion", () => {
  it.each([
    ["propietaria de un equipo", { is_personal: false, role: "owner" }, true],
    ["administradora de un equipo", { is_personal: false, role: "admin" }, true],
    // Los roles a los que la API responde 403.
    ["miembro", { is_personal: false, role: "member" }, false],
    ["solo lectura", { is_personal: false, role: "viewer" }, false],
    ["dueña de su organización personal, que no tiene equipo", { is_personal: true, role: "owner" }, false],
    ["mientras no se sabe cuál es la activa", undefined, false],
  ])("%s", (_caso, organizacion, gestiona) => {
    expect(gestionaOrganizacion(organizacion)).toBe(gestiona);
  });

  it("comparte la lista de roles con la pantalla de Dirección", () => {
    expect([...ROLES_GESTION].sort()).toEqual(["admin", "owner"]);
  });
});

describe("routeSlug", () => {
  it.each([
    ["/mercado", "mercado"],
    ["mercado", "mercado"],
    ["/oportunidades/p-1", "oportunidades"],
    ["/competidores/empresa/42", "competidores"],
    ["/mercado?vista=geografia", "mercado"],
    ["/mercado#seccion", "mercado"],
    ["/mercado?vista=cpv#tabla", "mercado"],
    ["/", ""],
    ["", ""],
  ])("de «%s» se queda con «%s»", (ruta, slug) => {
    expect(routeSlug(ruta)).toBe(slug);
  });
});

describe("findConsoleSpace", () => {
  it.each([
    ["/radar", "radar"],
    ["/mercado?vista=cpv", "mercado"],
    ["/organos/ficha?organo=Aena", "organos"],
    ["/cuentas/12", undefined],
    ["/oportunidades/p-1", "oportunidades"],
    // Ruta heredada: ya no es un espacio, es una vista de `/mercado`.
    ["/tendencias", undefined],
    ["/no-existe", undefined],
  ])("%s → %s", (ruta, key) => {
    expect(findConsoleSpace(ruta)?.key).toBe(key);
  });
});

describe("isSpaceImplemented / landingHref", () => {
  const pendiente = { ...espacio("mercado"), slug: "espacio-sin-construir" };

  it("todos los espacios están construidos, así que el rail apunta a la ruta propia", () => {
    expect(espacio("resumen").views).toBeUndefined();
    for (const space of CONSOLE_SPACES) {
      expect(isSpaceImplemented(space)).toBe(true);
      expect(landingHref(space)).toBe(`/${space.slug}`);
    }
  });

  it("un espacio con vistas pero sin ruta propia aterriza en la primera heredada, no en un 404", () => {
    expect(isSpaceImplemented(pendiente)).toBe(false);
    expect(landingHref(pendiente)).toBe("/tecnologias");
  });

  it("cae a su propio slug si ninguna vista declara ruta heredada", () => {
    expect(landingHref({ ...pendiente, views: [{ key: "unica", label: "Única" }] })).toBe("/espacio-sin-construir");
  });
});

describe("legacyRedirects frente a los espacios", () => {
  const redirects = legacyRedirects().map(({ source, destination }) => ({ from: source, to: destination }));

  it("manda cada ruta absorbida a la vista que la sustituye", () => {
    // Las vistas que se fundieron en otra también: su ruta sigue redirigiendo.
    const fusionadas = Object.values(VISTAS_FUSIONADAS)
      .flat()
      .filter((vista) => vista.from);
    expect(redirects).toHaveLength(absorbidas.length + fusionadas.length);
    expect(redirects).toEqual(
      expect.arrayContaining([
        { from: "/competidores", to: "/competencia?vista=competidores" },
        { from: "/mi-cuenta", to: "/mi-perfil?vista=privacidad" },
        { from: "/pipeline-alertas", to: "/mi-pipeline?vista=agenda" },
        { from: "/renovaciones", to: "/mi-pipeline?vista=renovaciones" },
      ]),
    );
  });

  it("no colisiona con un espacio existente: se redirigiría a sí misma en bucle", () => {
    const slugs = CONSOLE_SPACES.map((space) => `/${space.slug}`);
    expect(redirects.filter(({ from }) => slugs.includes(from))).toEqual([]);
  });

  it("toda ruta absorbida resuelve a una vista real de su espacio", () => {
    for (const { from } of redirects) {
      const { space, view } = spaceAbsorbing(from.slice(1))!;
      const claves = space.views?.map(({ key }) => key);
      expect(claves, from).toContain(view);
    }
  });
});

describe("spaceAbsorbing", () => {
  it.each([
    ["tecnologias", "mercado", "tecnologias"],
    ["observabilidad", "ops", "observabilidad"],
    ["empresas", "competencia", "empresas"],
    // Vistas que se fundieron en otra: la vista donde viven hoy.
    ["tendencias-cpv", "mercado", "tecnologias"],
    ["feature-flags", "ops", "administracion"],
    ["webhooks", "ops", "administracion"],
  ])("%s la absorbió %s › %s", (slug, key, view) => {
    expect(spaceAbsorbing(slug)).toEqual({ space: expect.objectContaining({ key }), view });
  });

  it("devuelve undefined para una ruta que nadie absorbió", () => {
    expect(spaceAbsorbing("resumen")).toBeUndefined();
    expect(spaceAbsorbing("no-existe")).toBeUndefined();
  });
});
