/**
 * Registro de páginas y su contrato de filtros globales.
 *
 * La NAVEGACIÓN (rail, vistas, redirects) vive en `lib/console-spaces.ts` +
 * `lib/space-views.ts` — única fuente desde la retirada del cromo heredado
 * (2026-08: breadcrumb, pestañas de sección y KPI bar, muertos al quedar
 * construidos los 14 espacios). Este módulo conserva lo que la consola sigue
 * consumiendo: el catálogo de páginas (`ALL_PAGES`/`findPage`, buscador ⌘K y
 * atajos) y el contrato de filtros por página que la barra de ámbito deriva —
 * para un espacio, vía las rutas que absorbe (`SPACE_VIEWS`).
 */

import { ESPACIOS_ABSORBIDOS, SPACE_VIEWS, VISTAS_FUSIONADAS } from "@/lib/space-views";

export type GlobalFilterKey =
  | "q"
  | "fecha"
  | "ccaa"
  | "tecnologia"
  | "estado"
  | "importe"
  // F1.1 — sólo los aplica el listado (`GET /licitaciones`).
  | "procedimiento"
  | "provincia"
  | "importe_max";

/**
 * Filtros que una página tiene que **declarar** para verlos (F1.1).
 *
 * El resto del ámbito se asume aplicado cuando la página no dice lo contrario
 * (`globalFilterKeys` ausente = todos): es el comportamiento histórico y lo
 * cumplen porque sus endpoints aceptan esos parámetros. Estos tres no: hoy
 * sólo los entiende el listado, y un endpoint analítico que no los conoce los
 * ignora en silencio. Ofrecerlos en todas las pantallas sería pintar filtros
 * inertes, que es lo que la barra de ámbito existe para no hacer.
 */
export const FILTROS_OPT_IN: readonly GlobalFilterKey[] = ["procedimiento", "provincia", "importe_max"];

export interface NavPage {
  label: string;
  slug: string;
  /** Qué hay en la página, en lenguaje de usuario (se lee en el `title` de los atajos del Resumen). */
  description: string;
  /**
   * Contrato de filtros globales: si es `false`, la página NO consume el
   * estado de filtros (GlobalFilterBar y KPI bar se ocultan para no mentir).
   * Ausente equivale a `true`.
   */
  usesGlobalFilters?: boolean;
  /**
   * Subconjunto de filtros globales que la página aplica de verdad. Si se
   * define, la GlobalFilterBar muestra SOLO esos controles (aunque
   * `usesGlobalFilters` sea `false`, para no mostrar filtros inertes). El KPI
   * bar sigue gobernado por `usesGlobalFilters`.
   */
  globalFilterKeys?: GlobalFilterKey[];
  /**
   * Subconjunto de `globalFilterKeys` cuya selección reemplaza el valor
   * anterior en vez de acumularse en chips. Pensado para páginas de acción
   * como Radar, donde "varias tecnologías a la vez" no tiene un significado
   * operativo claro.
   */
  singleValueFilterKeys?: GlobalFilterKey[];
  /** Filtros de {@link FILTROS_OPT_IN} que la página aplica además del resto. */
  optInFilterKeys?: GlobalFilterKey[];
  /** La comunidad del ámbito no recorta esta página, pero sí se resalta en ella. */
  resaltaCcaa?: boolean;
}

export interface NavSection {
  label: string;
  pages: NavPage[];
}

export const SECTIONS: NavSection[] = [
  {
    label: "Radar",
    pages: [
      {
        label: "Radar",
        slug: "radar",
        // Ni "recientes" ni "por afinidad": es el top del mercado abierto por
        // score, y la afinidad es una dimensión de seis que además suele estar
        // desactivada. Tampoco «encajan con tu perfil»: quien no lo ha
        // rellenado también lo lee (`console-spaces.ts` y el pie del Radar).
        description: "Las licitaciones abiertas con mejor puntuación.",
        usesGlobalFilters: false,
        globalFilterKeys: ["tecnologia"],
        singleValueFilterKeys: ["tecnologia"],
      },
    ],
  },
  {
    label: "Oportunidades",
    pages: [
      {
        label: "Oportunidades",
        slug: "oportunidades",
        description: "Las licitaciones que persigue tu equipo: decisión, responsables, oferta y resultado.",
        usesGlobalFilters: false,
      },
    ],
  },
  {
    label: "Organización",
    pages: [
      {
        label: "Equipo",
        slug: "equipo",
        description: "Quién está en tu organización y qué puede hacer.",
        usesGlobalFilters: false,
      },
    ],
  },
  {
    label: "Inicio",
    pages: [
      {
        label: "Resumen",
        slug: "resumen",
        // Describía «top licitaciones» —un panel que la pantalla no tiene desde
        // hace dos rediseños, servido por `/analytics/resumen/top`, que sigue
        // vivo en el backend sin un solo consumidor. La ficha ahora enumera lo
        // que se pinta de verdad, en el orden en que se pinta.
        description:
          "Tus compromisos del día, lo que exige atención en el mercado abierto y las publicaciones del ámbito.",
      },
    ],
  },
  {
    label: "Licitaciones",
    pages: [
      {
        label: "Licitaciones",
        slug: "detalle",
        description: "Todas las licitaciones, con filtros y exportación a Excel o CSV.",
        // Consume `GET /licitaciones`, que sí filtra por ellos (F1.1).
        optInFilterKeys: ["procedimiento", "provincia", "importe_max"],
      },
    ],
  },
  {
    label: "Tendencias",
    pages: [
      {
        label: "Tendencias",
        slug: "tendencias",
        description: "Cómo evolucionan cada mes las publicaciones y los importes.",
      },
      {
        label: "Tendencias CPV",
        slug: "tendencias-cpv",
        description: "Importes por CPV a lo largo del tiempo, con su previsión.",
        // Lo que acepta `GET /analytics/trends-cpv`; el resto la barra no lo ofrecía en vano.
        globalFilterKeys: ["fecha", "ccaa", "tecnologia"],
      },
      {
        label: "Calendario",
        slug: "calendario",
        description: "Qué semanas y qué días del año se publica más.",
      },
    ],
  },
  {
    label: "Mercado",
    pages: [
      {
        label: "Órganos",
        slug: "organos",
        description: "Qué órganos contratan más y qué tiene cada uno en marcha.",
      },
      {
        label: "Geografía",
        slug: "geografia",
        description: "Dónde se licita: por comunidad autónoma y por importe.",
        // `GET /analytics/geography` solo filtra por fechas y tecnología.
        globalFilterKeys: ["fecha", "tecnologia"],
        resaltaCcaa: true,
      },
      {
        label: "Tecnologías",
        slug: "tecnologias",
        description: "Qué tecnologías piden las licitaciones (SAP, Oracle, Salesforce…) y cómo evolucionan.",
        // `GET /analytics/tecnologias` solo filtra por fechas y CCAA.
        globalFilterKeys: ["fecha", "ccaa"],
      },
    ],
  },
  {
    label: "Competencia",
    pages: [
      {
        label: "Competidores",
        slug: "competidores",
        description: "Quién gana, con qué cuota y frente a quién.",
        // `GET /analytics/competitors` no busca por texto ni acota por importe máximo.
        globalFilterKeys: ["fecha", "ccaa", "tecnologia", "estado", "importe"],
      },
      {
        label: "Empresas",
        slug: "empresas",
        description: "Fichas de empresa: identidad, alias, seguimiento y alias por revisar.",
        usesGlobalFilters: false,
      },
      {
        label: "UTEs",
        slug: "utes",
        description: "Uniones temporales de empresas: quién se alía con quién y qué ganan.",
        // `GET /analytics/utes` solo filtra por fechas y CCAA.
        globalFilterKeys: ["fecha", "ccaa"],
      },
    ],
  },
  {
    label: "Agenda",
    pages: [
      {
        label: "Agenda",
        slug: "pipeline-alertas",
        description: "Lo que vence pronto: tus plazos, tus tareas y los avisos sin revisar.",
        usesGlobalFilters: false,
        globalFilterKeys: ["tecnologia", "ccaa"],
        singleValueFilterKeys: ["tecnologia", "ccaa"],
      },
      {
        label: "Renovaciones",
        slug: "renovaciones",
        description:
          "Contratos de cualquier adjudicatario que vencen pronto: cartera en juego por empresa y riesgo de cambio.",
        usesGlobalFilters: false,
        // Los criterios de una regla de Mi Watchlist: el aviso de vencimientos
        // de un segmento enlaza aquí con ellos puestos. Ni fechas ni estado:
        // son de la publicación, y esto ya está adjudicado.
        globalFilterKeys: ["q", "ccaa", "tecnologia", "importe"],
        optInFilterKeys: ["procedimiento", "provincia", "importe_max"],
      },
      {
        label: "Mi Watchlist",
        slug: "mi-watchlist",
        description: "Avisos de las licitaciones que cumplen tus reglas.",
        usesGlobalFilters: false,
      },
      {
        label: "Mi perfil",
        slug: "mi-perfil",
        description: "Qué te interesa y cuánto pesa cada criterio en la puntuación.",
        usesGlobalFilters: false,
      },
    ],
  },
  {
    label: "Investigador",
    pages: [
      {
        label: "Investigador",
        slug: "investigador",
        description: "Pregunta o busca dentro de las licitaciones y sus pliegos.",
        // Lo que aceptan `POST /search/semantic` y `POST /ask`. El estado y el
        // importe se escriben en la frase («abiertas», «más de 500.000 €»).
        globalFilterKeys: ["fecha", "ccaa", "tecnologia"],
      },
    ],
  },
  {
    label: "Ops",
    pages: [
      {
        label: "Observabilidad",
        slug: "observabilidad",
        description: "Rendimiento, registros de la ingesta y estado de cada paso.",
        usesGlobalFilters: false,
      },
      {
        label: "Calidad de datos",
        slug: "calidad-datos",
        description: "Qué campos faltan, cuánto hace de la última ingesta y qué ha fallado.",
        usesGlobalFilters: false,
      },
    ],
  },
  {
    label: "Administración",
    pages: [
      {
        label: "Administración",
        slug: "administracion",
        description: "Usuarios, claves de API y la cola de tareas fallidas.",
        usesGlobalFilters: false,
      },
      {
        label: "Feature flags",
        slug: "feature-flags",
        description: "Activar y desactivar funciones, también para una parte de los usuarios.",
        usesGlobalFilters: false,
      },
      {
        label: "Active learning",
        slug: "active-learning",
        description: "Etiquetar a mano las licitaciones que el modelo no sabe clasificar.",
        usesGlobalFilters: false,
      },
    ],
  },
];

/**
 * Flat list of all pages for quick lookup.
 */
export const ALL_PAGES = SECTIONS.flatMap((s) => s.pages.map((p) => ({ ...p, section: s.label })));

/**
 * Find a page by its slug.
 */
export function findPage(slug: string) {
  return ALL_PAGES.find((p) => p.slug === slug);
}

/**
 * Página heredada de la que una vista toma su contrato: la ruta que absorbe, o
 * —si es la vista de un espacio retirado por entero que no absorbía ruta
 * propia, como la cola de revisión de Empresas— la de ese espacio. El `?vista=`
 * de una que se fundió en otra vale por el de la vista que se abre.
 */
function paginaDeVista(slug: string, vista: string): NavPage | undefined {
  const abierta = VISTAS_FUSIONADAS[slug]?.find((fusionada) => fusionada.key === vista)?.en ?? vista;
  const view = SPACE_VIEWS[slug]?.find((candidata) => candidata.key === abierta);
  if (!view) return undefined;
  if (view.from) return findPage(view.from);
  const absorbido = ESPACIOS_ABSORBIDOS.find(
    (candidato) => candidato.en === slug && Object.values(candidato.vistas).includes(vista),
  );
  return absorbido ? findPage(absorbido.slug) : undefined;
}

/**
 * Página de la que una pantalla toma su contrato de filtros.
 *
 * Un espacio no lo declara a mano: lo hereda de la ruta que absorbió la vista que
 * se mira (`lib/space-views.ts`). Sin `vista`, o con una que no hereda ninguna
 * página, vale la primera, que es la que se abre: con la unión de todas, la
 * Agenda ofrecía en Pendiente la búsqueda y el importe, que solo aplica
 * Renovaciones.
 */
function paginaDe(slug: string, vista?: string | null): NavPage | undefined {
  const entrada = SPACE_VIEWS[slug]?.[0]?.key;
  return (
    findPage(slug) ??
    (vista ? paginaDeVista(slug, vista) : undefined) ??
    (entrada ? paginaDeVista(slug, entrada) : undefined)
  );
}

/**
 * ¿La pantalla es de la persona y no del mercado? En Ajustes no hay ningún dato
 * que exportar, filtrar ni actualizar: la barra de ámbito deja solo Buscar y la
 * campana.
 */
export function esPantallaDeCuenta(pathname: string): boolean {
  return pathname.replace(/^\//, "").split("/")[0] === "ajustes";
}

/**
 * Espacios que no leen el ámbito y no absorben ninguna ruta que lo declare: sin
 * esto caían en «ruta desconocida = todos» y la barra ofrecía filtros que no
 * cambiaban nada en Dirección ni en Ajustes.
 */
const ESPACIOS_SIN_AMBITO: ReadonlySet<string> = new Set(["direccion", "ajustes"]);

/** En Órganos, las listas de todo el mercado. Lo que sigue el equipo y la ficha se ven enteros. */
const ORGANOS_CON_AMBITO: ReadonlySet<string | null | undefined> = new Set(["todos", "reparto"]);

/**
 * Whether the page at `pathname` consumes the global filter state.
 * Rutas desconocidas devuelven `true` (comportamiento histórico). `vista` es
 * el `?vista=` de un espacio: ver `paginaDe`.
 */
export function pathUsesGlobalFilters(pathname: string, vista?: string | null): boolean {
  const slug = pathname.replace(/^\//, "").split("/")[0];
  if (ESPACIOS_SIN_AMBITO.has(slug)) return false;
  if (slug === "organos") return pathname === "/organos" && ORGANOS_CON_AMBITO.has(vista);
  return paginaDe(slug, vista)?.usesGlobalFilters !== false;
}

/**
 * Subrutas con su propio contrato de filtros. La ficha de empresa traduce CCAA,
 * tecnología, importe mínimo y fechas (`company-profile.tsx`); heredaba el del
 * espacio y la barra ofrecía estado y búsqueda que no cambiaban nada.
 */
const SUBRUTAS_CON_FILTROS: ReadonlyArray<readonly [string, GlobalFilterKey[]]> = [
  ["/competencia/empresa/", ["fecha", "ccaa", "tecnologia", "importe"]],
];

/**
 * Subconjunto de filtros globales que la página aplica, o `null` cuando la
 * página consume todos (comportamiento por defecto). La GlobalFilterBar usa
 * esto para renderizar solo los controles relevantes.
 */
export function pageGlobalFilterKeys(pathname: string, vista?: string | null): GlobalFilterKey[] | null {
  const subruta = SUBRUTAS_CON_FILTROS.find(([prefijo]) => pathname.startsWith(prefijo));
  if (subruta) return subruta[1];
  const slug = pathname.replace(/^\//, "").split("/")[0];
  return paginaDe(slug, vista)?.globalFilterKeys ?? null;
}

/** Filtros opt-in ({@link FILTROS_OPT_IN}) que la página aplica. */
export function pageOptInFilterKeys(pathname: string, vista?: string | null): GlobalFilterKey[] {
  const slug = pathname.replace(/^\//, "").split("/")[0];
  return paginaDe(slug, vista)?.optInFilterKeys ?? [];
}

/** ¿La vista resalta la comunidad del ámbito en vez de recortar por ella? (`NavPage.resaltaCcaa`). */
export function pageResaltaCcaa(pathname: string, vista?: string | null): boolean {
  const slug = pathname.replace(/^\//, "").split("/")[0];
  const page = findPage(slug) ?? (vista ? paginaDeVista(slug, vista) : undefined);
  return page?.resaltaCcaa === true;
}

/**
 * Subconjunto de `pageGlobalFilterKeys` cuya selección reemplaza el valor
 * anterior en vez de acumularse (ver `NavPage.singleValueFilterKeys`).
 */
export function pageSingleValueFilterKeys(pathname: string): GlobalFilterKey[] {
  const slug = pathname.replace(/^\//, "").split("/")[0];
  const page = findPage(slug);
  return page?.singleValueFilterKeys ?? [];
}
