/**
 * Tests de la barra de ámbito (`components/layout/scope-bar.tsx`).
 *
 * La ScopeBar absorbió a la `GlobalFilterBar` de ocho `<select>` sueltos y, tras
 * la demolición del cromo heredado, es la única superficie que expone el ámbito
 * activo. Lo que hay que demostrar es que no se perdió nada al mover los
 * controles de sitio: cada filtro activo tiene su chip, quitar un chip llama al
 * setter correcto, deshacer/rehacer reflejan el historial, y el contrato por
 * página se respeta — una pantalla que no consume filtros no pinta chips
 * inertes, pero tampoco se calla si hay filtros activos que no aplican.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen, cleanup, fireEvent, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";

const {
  pathnameRef,
  vistaRef,
  filtersRef,
  filterParamsRef,
  historyRef,
  overviewRef,
  overviewKeyRef,
  metaEnabledRef,
  campanaRef,
  frescuraRef,
  paradasRef,
  setCommandOpen,
  undo,
  redo,
} = vi.hoisted(() => ({
  pathnameRef: { current: "/mercado" },
  // `?vista=` de la URL: el contrato de filtros de un espacio es el de la vista.
  vistaRef: { current: null as string | null },
  filtersRef: {
    current: {
      q: "",
      rango: { desde: null as string | null, hasta: null as string | null },
      estados: [] as string[],
      ccaas: [] as string[],
      tecnologias: [] as string[],
      importeMin: null as number | null,
      soloAbiertas: false,
      procedimientos: [] as string[],
      provincias: [] as string[],
      importeMax: null as number | null,
      setProcedimientos: vi.fn(),
      setProvincias: vi.fn(),
      setImporteMax: vi.fn(),
      setQ: vi.fn(),
      setRango: vi.fn(),
      setEstados: vi.fn(),
      setCcaas: vi.fn(),
      setTecnologias: vi.fn(),
      setImporteMin: vi.fn(),
      setSoloAbiertas: vi.fn(),
      resetFilters: vi.fn(),
    },
  },
  filterParamsRef: { current: {} as Record<string, string> },
  historyRef: { current: { canUndo: false, canRedo: false } },
  overviewRef: { current: { data: { total_licitaciones: 1234 }, isLoading: false } },
  // Clave con la que se pidió el recuento. Su último elemento son los params,
  // que es lo que hay que poder afirmar: la barra no puede contar con filtros
  // que la pantalla no aplica.
  overviewKeyRef: { current: [] as unknown[] },
  // `enabled` con el que se montó la consulta de `/meta/filters`.
  metaEnabledRef: { current: undefined as boolean | undefined },
  // Montajes y desmontajes de la campana: cada montaje abre un SSE.
  campanaRef: { montajes: 0, desmontajes: 0 },
  // Lo que devuelve `useDataFreshness`: «hace N» o nada si no hay registro.
  frescuraRef: { current: "hace 5 min" as string | null },
  paradasRef: { current: [] as { nombre: string; ultimo_dato: string }[] },
  setCommandOpen: vi.fn(),
  undo: vi.fn(),
  redo: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => pathnameRef.current,
  useSearchParams: () => new URLSearchParams(vistaRef.current ? { vista: vistaRef.current } : {}),
}));
vi.mock("@/lib/filters", () => ({
  useFilters: () => filtersRef.current,
  useFilterParams: () => filterParamsRef.current,
}));
vi.mock("@/lib/scope-history", () => ({
  useScopeHistory: () => ({ ...historyRef.current, undo, redo }),
}));
vi.mock("@/lib/ui-store", () => ({
  useUiStore: (selector: (s: unknown) => unknown) => selector({ setCommandOpen }),
}));
vi.mock("@/lib/search-history", () => ({
  useSearchHistory: () => ({ history: [], addToHistory: vi.fn() }),
}));
vi.mock("@/hooks/use-data-freshness", () => ({
  useDataFreshness: () => ({ relative: frescuraRef.current, fuentesParadas: paradasRef.current }),
}));
vi.mock("@/hooks/use-debounce", () => ({ useDebounce: (v: unknown) => v }));
vi.mock("@/lib/api-client", () => ({ fetchWithAuth: vi.fn() }));
// La barra monta DOS queries: el catálogo de `/meta/filters` y el recuento del
// ámbito. Se distinguen por el primer elemento de la clave; la del recuento
// además se registra para poder afirmar con qué params salió.
//
// El namespace es `"meta"` porque la clave canónica es `metaKeys.filters`
// (`["meta", "filters"]`, en `@/lib/query-keys`). Aquí va literal y no
// importado porque los factories de `vi.mock` se elevan por encima de los
// imports del fichero, así que referenciar el módulo desde dentro reventaría
// con «Cannot access before initialization». El precio de esa literal es que
// puede desincronizarse en silencio —ya pasó: al centralizar las claves, esta
// rama seguía comparando contra `"meta-filters"`, la query devolvía `undefined`
// y el desplegable de CCAA se pintaba vacío—, así que
// `test_la_clave_canonica_de_meta_no_ha_cambiado` de abajo lo vigila.
vi.mock("@tanstack/react-query", () => ({
  keepPreviousData: Symbol("keepPreviousData"),
  useQuery: ({ queryKey, enabled }: { queryKey: unknown[]; enabled?: boolean }) => {
    if (queryKey[0] === "meta") {
      // Se devuelve el catálogo esté o no habilitada, como haría una caché ya
      // caliente: lo que se afirma es cuándo se pide, vía `metaEnabledRef`.
      metaEnabledRef.current = enabled;
      return { data: { estado: [], ccaa: ["Madrid"], tecnologia: ["SAP"], cpv: [] } };
    }
    overviewKeyRef.current = queryKey;
    return overviewRef.current;
  },
}));
vi.mock("@/components/live-region", () => ({ useAnnounceOnChange: vi.fn() }));
// Los menús del marco llegan diferidos (`menus-diferidos.tsx`); aquí importa
// dónde viven, no su Radix.
vi.mock("@/components/layout/menus-diferidos", async () => {
  const React = await import("react");
  return {
    VistasDiferidas: () => null,
    ExportarDiferido: ({ label }: { label: string }) => React.createElement("button", { type: "button" }, label),
    CampanaDiferida: () => {
      React.useEffect(() => {
        campanaRef.montajes += 1;
        return () => {
          campanaRef.desmontajes += 1;
        };
      }, []);
      return React.createElement("span", { "data-testid": "campana" });
    },
  };
});

import { ScopeBar } from "@/components/layout/scope-bar";
import { marcarAmbitoIntroVista } from "@/components/onboarding/ambito-intro";
import { analyticsKeys, metaKeys } from "@/lib/query-keys";

describe("contrato con las claves de query", () => {
  it("el namespace de meta y el de analytics siguen siendo los que intercepta el mock", () => {
    // El mock de `useQuery` de este fichero decide qué devolver mirando
    // `queryKey[0]`. Si estas dos claves cambian de namespace, el mock deja de
    // interceptar y los tests del desplegable fallan con «no encuentro la opción
    // Madrid», que no dice nada de la causa. Este test sí la dice.
    expect(metaKeys.filters[0]).toBe("meta");
    expect(analyticsKeys.overview({})[0]).toBe("analytics");
    expect(metaKeys.filters[0]).not.toBe(analyticsKeys.overview({})[0]);
  });
});

const renderBar = () =>
  render(
    <TooltipProvider>
      <ScopeBar />
    </TooltipProvider>,
  );

/** Un chip se identifica por el botón «Quitar <clave> <valor>» que lleva dentro. */
const removeButton = (name: RegExp) => screen.getByRole("button", { name });

beforeEach(() => {
  vi.clearAllMocks();
  // La explicación de primer uso tiene su propio test (`ambito-intro.test.tsx`);
  // aquí se da por vista para que su texto no se cruce con el de la barra.
  marcarAmbitoIntroVista();
  pathnameRef.current = "/mercado";
  vistaRef.current = null;
  filterParamsRef.current = {};
  historyRef.current = { canUndo: false, canRedo: false };
  overviewRef.current = { data: { total_licitaciones: 1234 }, isLoading: false };
  overviewKeyRef.current = [];
  metaEnabledRef.current = undefined;
  campanaRef.montajes = 0;
  campanaRef.desmontajes = 0;
  frescuraRef.current = "hace 5 min";
  paradasRef.current = [];
  filtersRef.current = {
    ...filtersRef.current,
    q: "",
    rango: { desde: null, hasta: null },
    estados: [],
    soloAbiertas: false,
    ccaas: [],
    tecnologias: [],
    importeMin: null,
    procedimientos: [],
    provincias: [],
    importeMax: null,
  };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("ScopeBar — filtros del listado (F1.1)", () => {
  const conFiltrosDeListado = () => {
    filterParamsRef.current = { procedimiento: "1", provincia: "Sevilla", importe_max: "500000" };
    filtersRef.current = {
      ...filtersRef.current,
      procedimientos: ["1"],
      provincias: ["Sevilla"],
      importeMax: 500000,
    };
  };

  it("en Detalle, que los aplica, se pintan como chips y cuentan en el recuento", () => {
    pathnameRef.current = "/detalle";
    conFiltrosDeListado();
    renderBar();
    expect(screen.getByRole("button", { name: /Quitar provincia Sevilla/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Quitar importe < 500/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Quitar procedimiento/ })).toBeInTheDocument();
    expect(overviewKeyRef.current.at(-1)).toMatchObject({ provincia: "Sevilla" });
    expect(screen.queryByText(/no aplica[n]? en esta pantalla/)).not.toBeInTheDocument();
  });

  it("en una pantalla analítica que no los declara no se pintan y se avisa", () => {
    pathnameRef.current = "/mercado";
    conFiltrosDeListado();
    renderBar();
    expect(screen.queryByRole("button", { name: /Quitar provincia/ })).not.toBeInTheDocument();
    expect(overviewKeyRef.current.at(-1)).not.toHaveProperty("provincia");
    expect(screen.getByText("3 filtros activos no aplican en esta pantalla")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Quitarlos/ }));
    expect(filtersRef.current.setProvincias).toHaveBeenCalledWith([]);
    expect(filtersRef.current.setProcedimientos).toHaveBeenCalledWith([]);
    expect(filtersRef.current.setImporteMax).toHaveBeenCalledWith(null);
    expect(filtersRef.current.setCcaas).not.toHaveBeenCalled();
  });
});

describe("ScopeBar — exportar", () => {
  it("exporta el ámbito donde se aplica y no aparece donde no", () => {
    renderBar();
    expect(screen.getByRole("button", { name: "Exportar ámbito" })).toBeInTheDocument();
    cleanup();

    // Bajaba licitaciones generales desde una pantalla de reglas y favoritos.
    pathnameRef.current = "/mi-watchlist";
    renderBar();
    expect(screen.queryByRole("button", { name: /Exportar/ })).toBeNull();
  });
});

describe("ScopeBar — chips del ámbito", () => {
  it("no pinta ningún chip sin filtros activos", () => {
    renderBar();
    expect(screen.queryByRole("button", { name: /^Quitar / })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Añadir" })).toBeInTheDocument();
  });

  it("pinta un chip por cada filtro activo, incluido uno por valor múltiple", () => {
    filtersRef.current = {
      ...filtersRef.current,
      q: "sap",
      rango: { desde: "2026-01-01", hasta: "2026-06-30" },
      estados: ["PUB", "ADJ"],
      ccaas: ["Madrid"],
      tecnologias: ["SAP"],
      importeMin: 100000,
    };
    renderBar();

    expect(removeButton(/Quitar busca sap/)).toBeInTheDocument();
    expect(removeButton(/Quitar periodo 2026-01-01 → 2026-06-30/)).toBeInTheDocument();
    // Los multivalor generan un chip por valor, no uno agregado. El chip de
    // estado se rotula con la etiqueta y no con el código: `PUB` no le dice
    // nada a nadie, y menos `AGR`.
    expect(removeButton(/Quitar estado Publicada/)).toBeInTheDocument();
    expect(removeButton(/Quitar estado Adjudicada/)).toBeInTheDocument();
    expect(removeButton(/Quitar ccaa Madrid/)).toBeInTheDocument();
    expect(removeButton(/Quitar tecnología SAP/)).toBeInTheDocument();
    expect(removeButton(/Quitar importe/)).toBeInTheDocument();
  });

  it("un rango abierto por la derecha se lee «→ hoy», no «→ null»", () => {
    filtersRef.current = { ...filtersRef.current, rango: { desde: "2026-01-01", hasta: null } };
    renderBar();
    expect(removeButton(/Quitar periodo 2026-01-01 → hoy/)).toBeInTheDocument();
  });

  it("quitar el chip de búsqueda limpia solo la búsqueda", () => {
    filtersRef.current = { ...filtersRef.current, q: "sap" };
    renderBar();
    fireEvent.click(removeButton(/Quitar busca sap/));
    expect(filtersRef.current.setQ).toHaveBeenCalledWith("");
  });

  it("quitar un estado conserva los demás", () => {
    filtersRef.current = { ...filtersRef.current, estados: ["PUB", "ADJ"] };
    renderBar();
    // Se rotula con la etiqueta pero se filtra por el código: lo que llega al
    // setter —y por tanto a la URL y a la query— sigue siendo `ADJ`.
    fireEvent.click(removeButton(/Quitar estado Publicada/));
    expect(filtersRef.current.setEstados).toHaveBeenCalledWith(["ADJ"]);
  });

  it("quitar el periodo borra los dos extremos a la vez", () => {
    filtersRef.current = {
      ...filtersRef.current,
      rango: { desde: "2026-01-01", hasta: "2026-06-30" },
    };
    renderBar();
    fireEvent.click(removeButton(/Quitar periodo/));
    expect(filtersRef.current.setRango).toHaveBeenCalledWith({ desde: null, hasta: null });
  });
});

describe("ScopeBar — deshacer y rehacer", () => {
  it("sin historial no están; con uno de los dos, el otro sale deshabilitado", () => {
    renderBar();
    expect(screen.queryByRole("button", { name: /cambio de ámbito/ })).not.toBeInTheDocument();
    cleanup();

    historyRef.current = { canUndo: true, canRedo: false };
    renderBar();
    expect(screen.getByRole("button", { name: "Deshacer cambio de ámbito" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Rehacer cambio de ámbito" })).toBeDisabled();
  });

  it("habilita y dispara deshacer/rehacer cuando hay historial", () => {
    historyRef.current = { canUndo: true, canRedo: true };
    renderBar();

    const undoBtn = screen.getByRole("button", { name: "Deshacer cambio de ámbito" });
    const redoBtn = screen.getByRole("button", { name: "Rehacer cambio de ámbito" });
    expect(undoBtn).toBeEnabled();
    expect(redoBtn).toBeEnabled();

    fireEvent.click(undoBtn);
    fireEvent.click(redoBtn);
    expect(undo).toHaveBeenCalledTimes(1);
    expect(redo).toHaveBeenCalledTimes(1);
  });
});

describe("ScopeBar — recuento y sincronía", () => {
  // El recuento sale dos veces: en la fila de móvil (`scope-movil.tsx`) y en la
  // barra de escritorio; el CSS enseña una u otra. Las dos dicen lo mismo.
  it("muestra el recuento del ámbito", () => {
    renderBar();
    const recuentos = screen.getAllByText(/licitaciones/).map((el) => el.textContent);
    expect(recuentos).toEqual(["1234 licitaciones", "1234 licitaciones"]);
  });

  it("mientras carga no inventa un número", () => {
    overviewRef.current = { data: undefined as never, isLoading: true };
    renderBar();
    expect(screen.getAllByText("—")).toHaveLength(2);
  });

  it("dice cuándo se actualizaron los datos, en castellano", () => {
    renderBar();
    expect(screen.getByText("Actualizado hace 5 min")).toBeInTheDocument();
    expect(screen.queryByText(/sync/i)).not.toBeInTheDocument();
  });

  it("sin registro lo dice en una frase, sin jerga", () => {
    frescuraRef.current = null;
    renderBar();
    expect(screen.getByText("Sin actualizaciones registradas")).toBeInTheDocument();
  });

  it("también en las pantallas sin ámbito", () => {
    pathnameRef.current = "/mi-perfil";
    renderBar();
    expect(screen.getByText("Actualizado hace 5 min")).toBeInTheDocument();
  });

  it("no pinta un punto «en vivo» con pulso: ni la ingesta es en vivo ni el color decía nada", () => {
    // El punto verde con `animate-ping` salía igual con «hace 5 horas» y con
    // «sin registro», y se veía en cada pantalla, cien veces al día.
    const { container } = renderBar();
    expect(container.querySelector(".animate-ping")).toBeNull();
    expect(container.querySelector('[class*="animate-"]')).toBeNull();
  });
});

describe("ScopeBar — contrato de filtros por página", () => {
  it("en Ajustes solo quedan Buscar y la campana: no hay datos del mercado que acotar", () => {
    pathnameRef.current = "/ajustes";
    filterParamsRef.current = { q: "sap" };
    renderBar();

    expect(screen.getByRole("button", { name: /Buscar/ })).toBeInTheDocument();
    expect(screen.queryByText(/no aplica en esta pantalla/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Actualizado/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Exportar/ })).not.toBeInTheDocument();
  });

  it("en una pantalla sin ámbito no pinta chips inertes", () => {
    // `/mi-perfil` declara `usesGlobalFilters: false` en lib/navigation.
    pathnameRef.current = "/mi-perfil";
    filtersRef.current = { ...filtersRef.current, q: "sap" };
    renderBar();

    expect(screen.queryByRole("button", { name: /^Quitar / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Añadir" })).not.toBeInTheDocument();
  });

  it("sin filtros activos no dice que el ámbito no aplica", () => {
    pathnameRef.current = "/mi-perfil";
    renderBar();
    expect(screen.queryByText(/no aplica en esta pantalla/i)).not.toBeInTheDocument();
  });

  it("si hay filtros activos que no aplican, lo dice y ofrece limpiarlos", () => {
    // Callarse aquí es lo que hacía creer que la pantalla estaba filtrada.
    pathnameRef.current = "/mi-perfil";
    filterParamsRef.current = { q: "sap", ccaa: "Madrid" };
    renderBar();

    expect(screen.getByText(/El ámbito global no aplica en esta pantalla \(2 filtros activos\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Limpiar/ }));
    expect(filtersRef.current.resetFilters).toHaveBeenCalled();
  });

  it("manda la vista: Competencia › Empresas no aplica el ámbito aunque Competidores sí", () => {
    // Empresas fue un espacio sin ámbito; al pasar a ser vista de Competencia
    // no puede heredar una barra que el maestro no lee.
    pathnameRef.current = "/competencia";
    vistaRef.current = "empresas";
    renderBar();
    expect(screen.queryByRole("button", { name: "+ Añadir" })).not.toBeInTheDocument();
    cleanup();

    vistaRef.current = "competidores";
    renderBar();
    expect(screen.getByRole("button", { name: "+ Añadir" })).toBeInTheDocument();
  });

  it("singulariza el aviso con un solo filtro activo", () => {
    pathnameRef.current = "/mi-perfil";
    filterParamsRef.current = { q: "sap" };
    renderBar();
    expect(screen.getByText(/\(1 filtro activo\)/)).toBeInTheDocument();
  });
});

describe("ScopeBar — pantallas de subconjunto", () => {
  /**
   * El caso intermedio, que era el agujero: `/radar` declara
   * `globalFilterKeys: ["tecnologia"]`, así que el ámbito SÍ aplica —pero solo
   * en parte—. La barra pintaba el recuento pedido con `useFilterParams()`
   * completo: llegando desde Detalle con CCAA=Madrid decía «312 licitaciones»
   * mientras el Radar enseñaba el top nacional. Y el aviso honesto era
   * inalcanzable justo ahí, porque solo se mostraba cuando NADA aplicaba.
   */
  const conRadarFiltrado = () => {
    pathnameRef.current = "/radar";
    filterParamsRef.current = { ccaa: "Madrid", tecnologia: "SAP" };
    filtersRef.current = { ...filtersRef.current, ccaas: ["Madrid"], tecnologias: ["SAP"] };
  };

  it("pide el recuento solo con el subconjunto que la pantalla aplica", () => {
    conRadarFiltrado();
    renderBar();
    // El último elemento de la clave son los params de la petición.
    expect(overviewKeyRef.current.at(-1)).toEqual({ tecnologia: "SAP" });
  });

  it("no recorta nada donde la pantalla consume el ámbito entero", () => {
    filterParamsRef.current = { ccaa: "Madrid", tecnologia: "SAP" };
    renderBar(); // pathname por defecto: /mercado
    expect(overviewKeyRef.current.at(-1)).toEqual({ ccaa: "Madrid", tecnologia: "SAP" });
  });

  it("anuncia los filtros activos que la pantalla no aplica", () => {
    conRadarFiltrado();
    renderBar();
    expect(screen.getByText("1 filtro activo no aplica en esta pantalla")).toBeInTheDocument();
  });

  it("ofrece quitar solo los que no aplican, conservando los que sí", () => {
    conRadarFiltrado();
    renderBar();
    fireEvent.click(screen.getByRole("button", { name: /Quitarlo/ }));
    expect(filtersRef.current.setCcaas).toHaveBeenCalledWith([]);
    // Lo que la pantalla sí filtra no se toca: «Limpiar el ámbito» se lo
    // llevaría por delante, y por eso este botón es otro.
    expect(filtersRef.current.setTecnologias).not.toHaveBeenCalled();
    expect(filtersRef.current.resetFilters).not.toHaveBeenCalled();
  });

  it("se calla cuando todo lo activo cae dentro del subconjunto", () => {
    pathnameRef.current = "/radar";
    filterParamsRef.current = { tecnologia: "SAP" };
    filtersRef.current = { ...filtersRef.current, tecnologias: ["SAP"] };
    renderBar();
    expect(screen.queryByText(/no aplica[n]? en esta pantalla/)).not.toBeInTheDocument();
  });

  it("los chips y el recuento hablan del mismo corte", () => {
    conRadarFiltrado();
    renderBar();
    // El chip de CCAA no se pinta (no lo aplica la pantalla) y su param tampoco
    // viaja en la query: antes el chip desaparecía pero el filtro seguía contando.
    expect(screen.queryByRole("button", { name: /Quitar ccaa Madrid/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Quitar tecnología SAP/ })).toBeInTheDocument();
    expect(overviewKeyRef.current.at(-1)).not.toHaveProperty("ccaa");
  });
});

describe("ScopeBar — separador con el contenido", () => {
  /**
   * La barra es translúcida y se apoya sobre la tabla. El `border-b` fijo que
   * tenía dibujaba una línea dura también con el contenido en el tope, donde no
   * separa nada. Ahora el separador es el borde de scroll (`scroll-edge.tsx`):
   * existe sólo cuando hay algo desplazado por debajo.
   */
  it("no lleva borde duro, ni con ámbito ni sin él", () => {
    const { container } = renderBar();
    expect(container.querySelector("header")!.className).not.toContain("border-b");

    cleanup();
    pathnameRef.current = "/mi-perfil";
    const sinAmbito = renderBar();
    expect(sinAmbito.container.querySelector("header")!.className).not.toContain("border-b");
  });

  it("cuelga el borde de scroll, apagado mientras el contenido está en el tope", () => {
    const { container } = renderBar();
    expect(container.querySelector("[data-scroll-edge]")).toHaveAttribute("data-scroll-edge", "off");
  });

  it("también en las pantallas sin ámbito", () => {
    pathnameRef.current = "/mi-perfil";
    const { container } = renderBar();
    expect(container.querySelector("[data-scroll-edge]")).toHaveAttribute("data-scroll-edge", "off");
  });
});

describe("ScopeBar — utilidades", () => {
  it("el botón de buscar se llama como lo que enseña y anuncia su atajo", () => {
    // WCAG 2.5.3: el nombre accesible contiene el texto visible («Buscar»). El
    // «⌘K» es decoración para el lector: el atajo va en `aria-keyshortcuts`.
    renderBar();
    const boton = screen.getByRole("button", { name: "Buscar" });
    expect(boton).toHaveAttribute("aria-keyshortcuts", expect.stringContaining("K"));
  });

  it("el botón de buscar abre la paleta de comandos", () => {
    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "Buscar" }));
    expect(setCommandOpen).toHaveBeenCalledWith(true);
  });

  it("también en las pantallas sin ámbito", () => {
    pathnameRef.current = "/mi-perfil";
    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "Buscar" }));
    expect(setCommandOpen).toHaveBeenCalledWith(true);
  });
});

/**
 * «+ Añadir» llega diferido: su Radix Popover y el editor se descargan al
 * usarse (`ui/carga-diferida.tsx`), así que abrirlo se espera.
 */
async function abrirEditorDelAmbito() {
  fireEvent.click(screen.getByRole("button", { name: "+ Añadir" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByLabelText("Buscar licitaciones");
  return dialog;
}

describe("ScopeBar — editor del ámbito", () => {
  it("«+ Añadir» abre el editor con los controles que había sueltos en la barra", async () => {
    renderBar();
    const dialog = await abrirEditorDelAmbito();
    expect(within(dialog).getByLabelText("Buscar licitaciones")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Fecha desde")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Fecha hasta")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Añadir comunidad autónoma al ámbito")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Filtrar por tecnología")).toBeInTheDocument();
  });

  it("un preset de fecha fija el rango completo", async () => {
    renderBar();
    await abrirEditorDelAmbito();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Todo" }));
    expect(filtersRef.current.setRango).toHaveBeenCalledWith({ desde: null, hasta: null });
  });

  describe("los presets cuentan el día de Madrid, no el UTC", () => {
    // Entre las 00:00 y las 01:00/02:00 de Madrid el día UTC es todavía ayer:
    // «hasta hoy» salía ayer, y el 1 de enero «Este año» quedaba invertido
    // (desde el 1 de enero del año nuevo hasta el 31 de diciembre del viejo).
    afterEach(() => {
      vi.useRealTimers();
    });

    it("«Este año» el 1 de enero a las 00:30 va del 1 de enero al 1 de enero", async () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2027-01-01T00:30:00+01:00"));
      renderBar();
      await abrirEditorDelAmbito();
      fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Este año (YTD)" }));
      expect(filtersRef.current.setRango).toHaveBeenCalledWith({ desde: "2027-01-01", hasta: "2027-01-01" });
    });

    it("«Últimos 7 días» a las 00:30 de Madrid termina hoy", async () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2026-11-16T00:30:00+01:00"));
      renderBar();
      await abrirEditorDelAmbito();
      fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Últimos 7 días" }));
      expect(filtersRef.current.setRango).toHaveBeenCalledWith({ desde: "2026-11-09", hasta: "2026-11-16" });
    });
  });

  it("añadir una CCAA la acumula sin perder las que ya estaban", async () => {
    filtersRef.current = { ...filtersRef.current, ccaas: ["Cataluña"] };
    renderBar();
    await abrirEditorDelAmbito();
    // El control es un multi-select real (Popover + opciones), no un `<select>`
    // que "añade" al cambiar: se abre y se marca la opción.
    fireEvent.click(within(screen.getByRole("dialog")).getByLabelText("Añadir comunidad autónoma al ámbito"));
    fireEvent.click(screen.getByRole("option", { name: "Madrid" }));
    expect(filtersRef.current.setCcaas).toHaveBeenCalledWith(["Cataluña", "Madrid"]);
  });

  it("desmarcar una CCAA ya seleccionada la quita desde el propio control", async () => {
    filtersRef.current = { ...filtersRef.current, ccaas: ["Madrid"] };
    renderBar();
    await abrirEditorDelAmbito();
    fireEvent.click(within(screen.getByRole("dialog")).getByLabelText("Añadir comunidad autónoma al ámbito"));
    const option = screen.getByRole("option", { name: "Madrid" });
    expect(option).toHaveAttribute("aria-selected", "true");
    fireEvent.click(option);
    expect(filtersRef.current.setCcaas).toHaveBeenCalledWith([]);
  });

  it("sin filtros activos el editor no ofrece limpiar el ámbito", async () => {
    renderBar();
    const editor = await abrirEditorDelAmbito();
    expect(within(editor).queryByRole("button", { name: /Limpiar el ámbito/ })).not.toBeInTheDocument();
  });

  it("con filtros activos el editor ofrece limpiar el ámbito", async () => {
    filterParamsRef.current = { q: "sap" };
    renderBar();
    await abrirEditorDelAmbito();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /Limpiar el ámbito/ }));
    expect(filtersRef.current.resetFilters).toHaveBeenCalled();
  });
});

describe("ScopeBar — «Sólo abiertas»", () => {
  /**
   * No es un código de estado más: descarta los terminales, cualesquiera que
   * sean. Marcar PUB y EV a mano deja fuera `ADM` y cualquier código que la
   * fuente publique después, que es el fallo que traía el resumen.
   */
  it("pinta su chip cuando está activo", () => {
    filtersRef.current = { ...filtersRef.current, soloAbiertas: true };
    renderBar();
    expect(screen.getByText("Sólo abiertas")).toBeInTheDocument();
  });

  it("el chip se puede quitar", () => {
    filtersRef.current = { ...filtersRef.current, soloAbiertas: true };
    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "Quitar estado Sólo abiertas" }));
    expect(filtersRef.current.setSoloAbiertas).toHaveBeenCalledWith(false);
  });

  it("no pinta chip cuando está apagado", () => {
    renderBar();
    expect(screen.queryByText("Sólo abiertas")).not.toBeInTheDocument();
  });
});

describe("ScopeBar — búsqueda con espera", () => {
  /**
   * La búsqueda escribía en la URL en cada tecla, y cada escritura cambia la
   * clave de todas las consultas con filtros: en Resumen, siete peticiones por
   * letra y una entrada de deshacer por letra.
   */
  const abrirEditor = async () => within(await abrirEditorDelAmbito()).getByLabelText("Buscar licitaciones");

  it("la búsqueda llega a la URL 300 ms después de la última tecla, no en cada una", async () => {
    renderBar();
    const campo = await abrirEditor();
    // Sólo `setTimeout`: el popover de Radix ya está abierto y no se toca.
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });

    fireEvent.change(campo, { target: { value: "s" } });
    fireEvent.change(campo, { target: { value: "sa" } });
    fireEvent.change(campo, { target: { value: "sap" } });
    expect(campo).toHaveValue("sap");
    expect(filtersRef.current.setQ).not.toHaveBeenCalled();

    act(() => vi.advanceTimersByTime(299));
    expect(filtersRef.current.setQ).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(filtersRef.current.setQ).toHaveBeenCalledTimes(1);
    expect(filtersRef.current.setQ).toHaveBeenCalledWith("sap");
  });

  it("Enter la aplica en el acto, sin esperar", async () => {
    renderBar();
    const campo = await abrirEditor();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });

    fireEvent.change(campo, { target: { value: "obras" } });
    fireEvent.keyDown(campo, { key: "Enter" });
    expect(filtersRef.current.setQ).toHaveBeenCalledWith("obras");

    // Y no queda una segunda escritura pendiente.
    act(() => vi.advanceTimersByTime(1000));
    expect(filtersRef.current.setQ).toHaveBeenCalledTimes(1);
  });

  it("cerrar el editor antes de que venza la espera no pierde lo tecleado", async () => {
    renderBar();
    const campo = await abrirEditor();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });

    fireEvent.change(campo, { target: { value: "sap" } });
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    act(() => vi.advanceTimersByTime(300));
    expect(filtersRef.current.setQ).toHaveBeenCalledWith("sap");
  });

  it("si la búsqueda cambia fuera (deshacer, limpiar, un enlace), el campo se pone a su altura", async () => {
    const { rerender } = renderBar();
    const campo = await abrirEditor();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });

    fireEvent.change(campo, { target: { value: "sap" } });
    filtersRef.current = { ...filtersRef.current, q: "obras" };
    rerender(
      <TooltipProvider>
        <ScopeBar />
      </TooltipProvider>,
    );
    expect(within(screen.getByRole("dialog")).getByLabelText("Buscar licitaciones")).toHaveValue("obras");

    // Lo que se estaba tecleando no pisa el valor que llegó de fuera.
    act(() => vi.advanceTimersByTime(1000));
    expect(filtersRef.current.setQ).not.toHaveBeenCalled();
  });
});

describe("ScopeBar — la campana se monta una sola vez", () => {
  /**
   * Cada rama de la barra pintaba su propia campana. Al pasar de un espacio
   * con ámbito a otro sin él, React la desmontaba: entonces cerraba y reabría
   * un SSE; hoy perdería el menú abierto y repetiría la consulta.
   */
  const conRuta = (ruta: string, rerender: (ui: React.ReactElement) => void) => {
    pathnameRef.current = ruta;
    rerender(
      <TooltipProvider>
        <ScopeBar />
      </TooltipProvider>,
    );
  };

  it("sobrevive al paso entre pantallas con y sin ámbito", () => {
    const { rerender } = renderBar(); // /mercado: con ámbito
    expect(screen.getByRole("button", { name: "+ Añadir" })).toBeInTheDocument();
    const campana = screen.getByTestId("campana");

    conRuta("/mi-perfil", rerender); // sin ámbito
    expect(screen.queryByRole("button", { name: "+ Añadir" })).not.toBeInTheDocument();
    conRuta("/mercado", rerender);
    conRuta("/mi-perfil", rerender);

    expect(campanaRef.montajes).toBe(1);
    expect(campanaRef.desmontajes).toBe(0);
    // Es el mismo nodo, no uno nuevo con el mismo aspecto.
    expect(screen.getByTestId("campana")).toBe(campana);
  });
});

describe("ScopeBar — una fuente que ha dejado de publicar", () => {
  const PLACSP = { nombre: "PLACSP", ultimo_dato: "2026-12-14T20:18:00+00:00" };

  it("lo dice con la fecha del último dato, también donde el ámbito no aplica", () => {
    paradasRef.current = [PLACSP];
    for (const ruta of ["/mercado", "/mi-perfil"]) {
      pathnameRef.current = ruta;
      renderBar();
      expect(screen.getByText(/Los datos de PLACSP llegan hasta el lun 14 dic/)).toBeInTheDocument();
      cleanup();
    }
  });

  it("con todas al día no ocupa sitio", () => {
    renderBar();
    expect(screen.queryByText(/llegan hasta el/)).not.toBeInTheDocument();
  });
});

describe("ScopeBar — catálogo de filtros bajo demanda", () => {
  /**
   * `/meta/filters` sólo lo usa el editor, que casi nunca se abre, y se pedía
   * en cada carga de cada pantalla con ámbito.
   */
  it("no lo pide al montar la barra", () => {
    renderBar();
    expect(metaEnabledRef.current).toBe(false);
  });

  it("lo adelanta al acercar el puntero a «+ Añadir»", () => {
    renderBar();
    fireEvent.pointerEnter(screen.getByRole("button", { name: "+ Añadir" }));
    expect(metaEnabledRef.current).toBe(true);
  });

  it("lo adelanta al llegar con el teclado a «+ Añadir»", () => {
    renderBar();
    act(() => screen.getByRole("button", { name: "+ Añadir" }).focus());
    expect(metaEnabledRef.current).toBe(true);
  });

  it("lo pide al abrir el editor, y queda pedido al cerrarlo", async () => {
    renderBar();
    await abrirEditorDelAmbito();
    expect(metaEnabledRef.current).toBe(true);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(metaEnabledRef.current).toBe(true);
  });

  it("lo pide ya si un chip de procedimiento necesita su etiqueta", () => {
    // Sin el catálogo el chip enseñaría el código CODICE en vez del nombre.
    pathnameRef.current = "/detalle";
    filterParamsRef.current = { procedimiento: "1" };
    filtersRef.current = { ...filtersRef.current, procedimientos: ["1"] };
    renderBar();
    expect(metaEnabledRef.current).toBe(true);
  });

  it("donde el ámbito no aplica no lo pide nunca", () => {
    pathnameRef.current = "/mi-perfil";
    renderBar();
    expect(metaEnabledRef.current).toBe(false);
  });
});
