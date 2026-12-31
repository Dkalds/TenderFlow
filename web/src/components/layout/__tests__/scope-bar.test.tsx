/**
 * La barra de ámbito (`components/layout/scope-bar.tsx`), la única superficie
 * que expone los filtros activos: cada uno tiene su chip, y una pantalla que no
 * los aplica ni pinta chips inertes ni se calla que los hay.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, fireEvent, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";

const { estado, setters, campana, setCommandOpen, undo, redo } = vi.hoisted(() => ({
  // Lo que ve la barra; `beforeEach` lo devuelve a `INICIAL`.
  estado: {} as {
    ruta: string;
    // `?vista=` de la URL: el contrato de filtros de un espacio es el de la vista.
    vista: string | null;
    filtros: Record<string, unknown>;
    params: Record<string, string>;
    historial: { canUndo: boolean; canRedo: boolean };
    overview: { data?: { total_licitaciones: number }; isLoading: boolean };
    // La clave con la que se pidió el recuento: su último elemento son los params.
    overviewKey: unknown[];
    // `enabled` con el que se montó el recuento.
    overviewEnabled?: boolean;
    // `enabled` con el que se montó la consulta de `/meta/filters`.
    metaEnabled?: boolean;
    // Lo que devuelve `useDataFreshness`: «hace N» o nada si no hay registro.
    frescura: string | null;
    paradas: { nombre: string; ultimo_dato: string }[];
  },
  setters: {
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
  campana: { montada: vi.fn(), desmontada: vi.fn() },
  setCommandOpen: vi.fn(),
  undo: vi.fn(),
  redo: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => estado.ruta,
  useSearchParams: () => new URLSearchParams(estado.vista ? { vista: estado.vista } : {}),
}));
vi.mock("@/lib/filters", () => ({
  useFilters: () => ({ ...estado.filtros, ...setters }),
  useFilterParams: () => estado.params,
  useWithFilters: () => (path: string) => path,
}));
vi.mock("@/lib/scope-history", () => ({ useScopeHistory: () => ({ ...estado.historial, undo, redo }) }));
vi.mock("@/lib/ui-store", () => ({
  useUiStore: (selector: (s: unknown) => unknown) => selector({ setCommandOpen }),
}));
vi.mock("@/lib/search-history", () => ({ useSearchHistory: () => ({ history: [], addToHistory: vi.fn() }) }));
vi.mock("@/hooks/use-data-freshness", () => ({
  useDataFreshness: () => ({ relative: estado.frescura, fuentesParadas: estado.paradas }),
}));
vi.mock("@/hooks/use-debounce", () => ({ useDebounce: (v: unknown) => v }));
vi.mock("@/lib/api-client", () => ({ fetchWithAuth: vi.fn() }));
// La barra monta dos consultas: el catálogo de `/meta/filters` y el recuento del ámbito.
vi.mock("@tanstack/react-query", async () => {
  const { metaKeys } = await import("@/lib/query-keys");
  return {
    keepPreviousData: Symbol("keepPreviousData"),
    useQuery: ({ queryKey, enabled }: { queryKey: unknown[]; enabled?: boolean }) => {
      if (queryKey[0] === metaKeys.filters[0]) {
        // El catálogo se devuelve esté o no habilitada, como una caché caliente:
        // cuándo se pide lo dice `metaEnabled`.
        estado.metaEnabled = enabled;
        return { data: { estado: [], ccaa: ["Madrid"], tecnologia: ["SAP"], cpv: [] } };
      }
      estado.overviewKey = queryKey;
      estado.overviewEnabled = enabled;
      return estado.overview;
    },
  };
});
vi.mock("@/components/live-region", () => ({ useAnnounceOnChange: vi.fn() }));
// Los menús del marco llegan diferidos; aquí importa dónde viven, no su Radix.
vi.mock("@/components/layout/menus-diferidos", async () => {
  const React = await import("react");
  return {
    VistasDiferidas: () => null,
    ExportarDiferido: ({ label }: { label: string }) => <button type="button">{label}</button>,
    CampanaDiferida: () => {
      React.useEffect(() => {
        campana.montada();
        return () => campana.desmontada();
      }, []);
      return <span data-testid="campana" />;
    },
  };
});

import { ScopeBar } from "@/components/layout/scope-bar";
import { ScrollEdgeProvider, ScrollEdgeSentinel } from "@/components/layout/scroll-edge";
import { marcarAmbitoIntroVista } from "@/components/onboarding/ambito-intro";

const SIN_FILTROS = {
  q: "",
  rango: { desde: null, hasta: null },
  estados: [],
  ccaas: [],
  tecnologias: [],
  importeMin: null,
  soloAbiertas: false,
  procedimientos: [],
  provincias: [],
  importeMax: null,
};
const INICIAL: typeof estado = {
  ruta: "/mercado",
  vista: null,
  filtros: {},
  params: {},
  historial: { canUndo: false, canRedo: false },
  overview: { data: { total_licitaciones: 1234 }, isLoading: false },
  overviewKey: [],
  overviewEnabled: undefined,
  metaEnabled: undefined,
  frescura: "hace 5 min",
  paradas: [],
};

/** Pone lo que ve la barra; de `filtros`, solo lo que no esté vacío. */
const ver = ({ filtros, ...resto }: Partial<typeof estado>) =>
  Object.assign(estado, resto, filtros && { filtros: { ...SIN_FILTROS, ...filtros } });

const montar = (cambios: Partial<typeof estado> = {}) => {
  ver(cambios);
  return render(<ScopeBar />, { wrapper: TooltipProvider });
};

const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const sinBoton = (name: string | RegExp) => expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
const paramsDelRecuento = () => estado.overviewKey.at(-1);

beforeEach(() => {
  // La explicación de primer uso tiene su propio test (`ambito-intro.test.tsx`).
  marcarAmbitoIntroVista();
  ver(INICIAL);
});

describe("ScopeBar — en una pantalla con ámbito", () => {
  it("sin filtros no pinta chips y ofrece añadir, exportar y nada que deshacer", () => {
    montar();
    sinBoton(/^Quitar /);
    expect(screen.queryByText("Sólo abiertas")).not.toBeInTheDocument();
    expect(boton("+ Añadir")).toBeInTheDocument();
    expect(boton("Exportar ámbito")).toBeInTheDocument();
    sinBoton(/cambio de ámbito/);
  });

  it("con solo uno de los dos en el historial, el otro sale deshabilitado", () => {
    montar({ historial: { canUndo: true, canRedo: false } });
    expect(boton("Deshacer cambio de ámbito")).toBeEnabled();
    expect(boton("Rehacer cambio de ámbito")).toBeDisabled();
  });

  it("con historial, deshacer y rehacer se habilitan y disparan", () => {
    montar({ historial: { canUndo: true, canRedo: true } });
    fireEvent.click(boton("Deshacer cambio de ámbito"));
    expect(undo).toHaveBeenCalledTimes(1);
    expect(redo).not.toHaveBeenCalled();
    fireEvent.click(boton("Rehacer cambio de ámbito"));
    expect(redo).toHaveBeenCalledTimes(1);
  });

  it("da el recuento y cuándo se actualizaron los datos, en castellano y sin un punto «en vivo»", () => {
    const { container } = montar();
    // Dos veces: en la fila de móvil y en la barra de escritorio; el CSS enseña una u otra.
    expect(screen.getAllByText(/licitaciones/).map((el) => el.textContent)).toEqual([
      "1234 licitaciones",
      "1234 licitaciones",
    ]);
    expect(screen.getByText("Actualizado hace 5 min")).toBeInTheDocument();
    expect(screen.queryByText(/sync/i)).not.toBeInTheDocument();
    expect(container.querySelector('[class*="animate-"]')).toBeNull();
  });

  it("mientras carga no inventa un número, y sin registro de datos lo dice", () => {
    montar({ overview: { data: undefined, isLoading: true }, frescura: null });
    expect(screen.getAllByText("—")).toHaveLength(2);
    expect(screen.getByText("Sin actualizaciones registradas")).toBeInTheDocument();
  });

  it("pinta un chip por cada filtro activo, incluido uno por valor múltiple", () => {
    montar({
      filtros: {
        q: "sap",
        rango: { desde: "2026-01-01", hasta: "2026-06-30" },
        estados: ["PUB", "ADJ"],
        soloAbiertas: true,
        ccaas: ["Madrid"],
        tecnologias: ["SAP"],
        importeMin: 100000,
      },
    });
    for (const nombre of [
      /Quitar busca sap/,
      /Quitar periodo 2026-01-01 → 2026-06-30/,
      // Con la etiqueta: el código `PUB` no le dice nada a nadie.
      /Quitar estado Publicada/,
      /Quitar estado Adjudicada/,
      /Quitar ccaa Madrid/,
      /Quitar tecnología SAP/,
      /Quitar importe/,
    ]) {
      expect(boton(nombre)).toBeInTheDocument();
    }
    expect(screen.getByText("Sólo abiertas")).toBeInTheDocument();
  });

  it("un rango abierto por la derecha se lee «→ hoy», no «→ null»", () => {
    montar({ filtros: { rango: { desde: "2026-01-01", hasta: null } } });
    expect(boton(/Quitar periodo 2026-01-01 → hoy/)).toBeInTheDocument();
  });

  it.each([
    ["la búsqueda", { q: "sap" }, "Quitar busca sap", "setQ", ""],
    // Al setter, y con él a la URL, le llega el código y no la etiqueta.
    ["un estado y conserva los demás", { estados: ["PUB", "ADJ"] }, "Quitar estado Publicada", "setEstados", ["ADJ"]],
    [
      "los dos extremos del periodo a la vez",
      { rango: { desde: "2026-01-01", hasta: "2026-06-30" } },
      "Quitar periodo 2026-01-01 → 2026-06-30",
      "setRango",
      { desde: null, hasta: null },
    ],
    ["«Sólo abiertas»", { soloAbiertas: true }, "Quitar estado Sólo abiertas", "setSoloAbiertas", false],
  ] as const)("quitar el chip limpia %s", (_caso, filtros, nombre, setter, valor) => {
    montar({ filtros });
    fireEvent.click(boton(nombre));
    expect(setters[setter]).toHaveBeenCalledWith(valor);
  });
});

describe("ScopeBar — filtros del listado (F1.1)", () => {
  const LISTADO = {
    params: { procedimiento: "1", provincia: "Sevilla", importe_max: "500000" },
    filtros: { procedimientos: ["1"], provincias: ["Sevilla"], importeMax: 500000 },
  };

  it("en Detalle, que los aplica, se pintan como chips y cuentan en el recuento", () => {
    montar({ ruta: "/detalle", ...LISTADO });
    expect(boton(/Quitar provincia Sevilla/)).toBeInTheDocument();
    expect(boton(/Quitar importe < 500/)).toBeInTheDocument();
    expect(boton(/Quitar procedimiento/)).toBeInTheDocument();
    expect(paramsDelRecuento()).toMatchObject({ provincia: "Sevilla" });
    expect(screen.queryByText(/no aplica[n]? en esta pantalla/)).not.toBeInTheDocument();
  });

  it("en una pantalla analítica que no los declara no se pintan, se avisa y se pueden quitar solo ellos", () => {
    montar(LISTADO);
    sinBoton(/Quitar provincia/);
    expect(paramsDelRecuento()).not.toHaveProperty("provincia");
    expect(screen.getByText("3 filtros activos no aplican en esta pantalla")).toBeInTheDocument();
    fireEvent.click(boton(/Quitarlos/));
    expect(setters.setProvincias).toHaveBeenCalledWith([]);
    expect(setters.setProcedimientos).toHaveBeenCalledWith([]);
    expect(setters.setImporteMax).toHaveBeenCalledWith(null);
    expect(setters.setCcaas).not.toHaveBeenCalled();
  });
});

// `/radar` declara `globalFilterKeys: ["tecnologia"]`: el ámbito aplica solo en parte.
describe("ScopeBar — pantallas de subconjunto", () => {
  it("chips y recuento hablan del mismo corte, y lo que no aplica se anuncia y se quita sin tocar lo demás", () => {
    montar({
      ruta: "/radar",
      params: { ccaa: "Madrid", tecnologia: "SAP" },
      filtros: { ccaas: ["Madrid"], tecnologias: ["SAP"] },
    });
    expect(paramsDelRecuento()).toEqual({ tecnologia: "SAP" });
    expect(boton(/Quitar tecnología SAP/)).toBeInTheDocument();
    sinBoton(/Quitar ccaa Madrid/);
    expect(screen.getByText("1 filtro activo no aplica en esta pantalla")).toBeInTheDocument();

    fireEvent.click(boton(/Quitarlo/));
    expect(setters.setCcaas).toHaveBeenCalledWith([]);
    expect(setters.setTecnologias).not.toHaveBeenCalled();
    expect(setters.resetFilters).not.toHaveBeenCalled();
  });

  // En Geografía el mapa resalta la comunidad que se pulsa: «no aplica» lo desmentía.
  it.each([
    [{ ccaa: "Galicia" }, "La comunidad se resalta aquí, no recorta", "Quitarlo"],
    [
      { ccaa: "Galicia", importe_min: "100000" },
      "La comunidad se resalta aquí, no recorta · 1 filtro activo no aplica en esta pantalla",
      "Quitarlos",
    ],
    [{ importe_min: "100000" }, "1 filtro activo no aplica en esta pantalla", "Quitarlo"],
  ])("en Mercado › Geografía, con %j dice «%s»", (params, texto, quitar) => {
    montar({ vista: "geografia", params });
    expect(screen.getByText(texto)).toBeInTheDocument();
    expect(boton(quitar)).toBeInTheDocument();
  });

  it("se calla cuando todo lo activo cae dentro del subconjunto", () => {
    montar({ ruta: "/radar", params: { tecnologia: "SAP" }, filtros: { tecnologias: ["SAP"] } });
    expect(screen.queryByText(/no aplica[n]? en esta pantalla/)).not.toBeInTheDocument();
  });

  it("no recorta nada donde la pantalla consume el ámbito entero", () => {
    montar({ params: { ccaa: "Madrid", tecnologia: "SAP" } });
    expect(paramsDelRecuento()).toEqual({ ccaa: "Madrid", tecnologia: "SAP" });
  });
});

describe("ScopeBar — pantallas sin ámbito", () => {
  it("sin filtros activos no lo menciona, ni pinta chips inertes ni pide el catálogo, y conserva la frescura del dato", () => {
    montar({ ruta: "/mi-perfil", filtros: { q: "sap" } });
    expect(screen.queryByText(/no aplica en esta pantalla/i)).not.toBeInTheDocument();
    sinBoton(/^Quitar /);
    sinBoton("+ Añadir");
    expect(screen.getByText("Actualizado hace 5 min")).toBeInTheDocument();
    expect(estado.metaEnabled).toBe(false);
  });

  // Callarse aquí hacía creer que la pantalla estaba filtrada.
  it.each([
    ["1 filtro activo", { q: "sap" }],
    ["2 filtros activos", { q: "sap", ccaa: "Madrid" }],
  ])("con %s que no aplica, lo dice y ofrece limpiar", (cuantos, params) => {
    montar({ ruta: "/mi-perfil", params });
    expect(screen.getByText(new RegExp(`El ámbito global no aplica en esta pantalla \\(${cuantos}\\)`))).toBeVisible();
    fireEvent.click(boton(/Limpiar/));
    expect(setters.resetFilters).toHaveBeenCalled();
  });

  it("en Ajustes solo quedan Buscar y la campana: no hay datos del mercado que acotar", () => {
    montar({ ruta: "/ajustes", params: { q: "sap" } });
    expect(boton(/Buscar/)).toBeInTheDocument();
    expect(screen.queryByText(/no aplica en esta pantalla/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Actualizado/)).not.toBeInTheDocument();
    sinBoton(/Exportar/);
  });

  it("no ofrece exportar: bajaba licitaciones generales desde una pantalla de reglas y favoritos", () => {
    montar({ ruta: "/mi-watchlist" });
    sinBoton(/Exportar/);
  });

  it.each([
    ["empresas", 0],
    ["competidores", 1],
  ])("manda la vista: en Competencia › %s «+ Añadir» sale %i veces", (vista, veces) => {
    montar({ ruta: "/competencia", vista });
    expect(screen.queryAllByRole("button", { name: "+ Añadir" })).toHaveLength(veces);
  });
});

// En el Resumen la barra flota sobre el mapa: enseña menos y deja preguntar.
describe("ScopeBar — en el Resumen", () => {
  it("sigue acotando y deja preguntar, pero ni pide el recuento, ni lo pinta con la fecha del dato, ni exporta", () => {
    montar({ ruta: "/resumen" });
    expect(boton("+ Añadir")).toBeInTheDocument();
    expect(boton("Preguntar")).toBeInTheDocument();
    sinBoton(/Exportar/);
    expect(estado.overviewEnabled).toBe(false);
    // Tampoco con el dato en caché, que es lo que devuelve el doble.
    expect(screen.queryAllByText(/licitaciones|^—$|[Aa]ctualiza/)).toEqual([]);
  });

  it.each([
    ["/resumen", "Ver resultados", 0],
    ["/mercado", "Ver 1234 licitaciones", 1],
  ])("en móvil, la hoja de %s se cierra con «%s» y ofrece exportar %i veces", async (ruta, ver, veces) => {
    montar({ ruta });
    fireEvent.click(boton(/^Ámbito/));
    const hoja = within(await screen.findByRole("dialog", { name: "Ámbito" }));
    expect(hoja.getByRole("button", { name: ver })).toBeInTheDocument();
    expect(hoja.queryAllByRole("button", { name: "Exportar" })).toHaveLength(veces);
    expect(hoja.queryAllByText("1234 licitaciones")).toHaveLength(veces);
  });

  it("solo flota mientras el mapa existe: si la pantalla falla, el aviso no queda debajo", () => {
    const { container } = montar({ ruta: "/resumen" });
    expect(container.firstElementChild).toHaveClass("relative", "md:[body:has([data-carta])_&]:absolute");
    expect(container.querySelector("header")).toHaveClass("md:[body:has([data-carta])_&]:bg-transparent");
  });

  it("con una fuente parada deja de flotar: su aviso taparía el titular", () => {
    const { container } = montar({ ruta: "/resumen", paradas: [{ nombre: "PLACSP", ultimo_dato: "2026-12-24" }] });
    expect(screen.getByText(/Los datos de PLACSP llegan hasta/)).toBeInTheDocument();
    // Sigue con los colores del mapa.
    expect(container.firstElementChild).toHaveClass("relative", "dark");
    expect(container.firstElementChild).not.toHaveClass("md:[body:has([data-carta])_&]:absolute");
    expect(container.querySelector("header")).not.toHaveClass("md:[body:has([data-carta])_&]:bg-transparent");
  });

  it("recupera su fondo en cuanto algo se desplaza por debajo", () => {
    // jsdom no trae `IntersectionObserver`: este da el centinela por desplazado nada más mirarlo.
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(readonly avisar: (entradas: { isIntersecting: boolean }[]) => void) {}
        observe = () => this.avisar([{ isIntersecting: false }]);
        disconnect = () => {};
      },
    );
    ver({ ruta: "/resumen" });
    const { container } = render(
      <ScrollEdgeProvider>
        <ScopeBar />
        <ScrollEdgeSentinel />
      </ScrollEdgeProvider>,
      { wrapper: TooltipProvider },
    );
    vi.unstubAllGlobals();
    expect(container.firstElementChild).toHaveClass("md:[body:has([data-carta])_&]:absolute");
    expect(container.querySelector("header")).not.toHaveClass("md:[body:has([data-carta])_&]:bg-transparent");
  });

  it("no explica el ámbito a quien empieza; la siguiente pantalla sí, y ahí la barra es la de siempre", () => {
    window.localStorage.clear();
    const { container, rerender } = montar({ ruta: "/resumen" });
    const explicacion = () => screen.queryByRole("complementary", { name: "Qué es el ámbito" });
    expect(explicacion()).toBeNull();

    ver({ ruta: "/mercado" });
    rerender(<ScopeBar />);
    expect(explicacion()).toBeInTheDocument();
    expect(boton("Exportar ámbito")).toBeInTheDocument();
    sinBoton("Preguntar");
    expect(estado.overviewEnabled).toBe(true);
    expect(container.querySelector("header")).not.toHaveClass("md:[body:has([data-carta])_&]:bg-transparent");
  });
});

describe.each(["/mercado", "/mi-perfil"])("ScopeBar — con y sin ámbito (%s)", (ruta) => {
  it("Buscar se llama como lo que enseña, anuncia su atajo y abre la paleta", () => {
    montar({ ruta });
    // WCAG 2.5.3: el «⌘K» es decoración; el atajo va en `aria-keyshortcuts`.
    const buscar = boton("Buscar");
    expect(buscar).toHaveAttribute("aria-keyshortcuts", expect.stringContaining("K"));
    fireEvent.click(buscar);
    expect(setCommandOpen).toHaveBeenCalledWith(true);
  });

  it("el separador es el borde de scroll, apagado en el tope, y no un borde duro", () => {
    const { container } = montar({ ruta });
    expect(container.querySelector("header")!.className).not.toContain("border-b");
    expect(container.querySelector("[data-scroll-edge]")).toHaveAttribute("data-scroll-edge", "off");
  });

  it("si una fuente ha dejado de publicar lo dice con la fecha del último dato, y al día no ocupa sitio", () => {
    const { rerender } = montar({ ruta });
    expect(screen.queryByText(/llegan hasta el/)).not.toBeInTheDocument();

    ver({ paradas: [{ nombre: "PLACSP", ultimo_dato: "2026-12-14T20:18:00+00:00" }] });
    rerender(<ScopeBar />);
    expect(screen.getByText(/Los datos de PLACSP llegan hasta el lun 14 dic/)).toBeInTheDocument();
  });
});

it("Buscar, Exportar y la campana van fuera de la caja que se desplaza", () => {
  // Al final de esa caja, con la ficha anclada la campana quedaba fuera de la vista.
  const { container } = montar();
  const caja = container.querySelector<HTMLElement>('[data-slot="ambito-desplazable"]')!;
  expect(caja).toContainElement(boton("+ Añadir"));
  for (const util of [boton("Buscar"), boton("Exportar ámbito"), screen.getByTestId("campana")]) {
    expect(container.querySelector("header")).toContainElement(util);
    expect(caja).not.toContainElement(util);
  }
});

it("la campana se monta una sola vez al pasar entre pantallas con y sin ámbito", () => {
  // Remontarla perdería el menú abierto y repetiría la consulta.
  const { rerender } = montar();
  const nodo = screen.getByTestId("campana");

  for (const ruta of ["/mi-perfil", "/mercado", "/mi-perfil"]) {
    ver({ ruta });
    rerender(<ScopeBar />);
    expect(screen.queryAllByRole("button", { name: "+ Añadir" })).toHaveLength(ruta === "/mercado" ? 1 : 0);
  }

  expect(campana.montada).toHaveBeenCalledTimes(1);
  expect(campana.desmontada).not.toHaveBeenCalled();
  expect(screen.getByTestId("campana")).toBe(nodo);
});

/** Monta y abre «+ Añadir»: su Popover y el editor se descargan al usarse, así que se espera. */
async function abrirEditor(cambios: Partial<typeof estado> = {}) {
  const { rerender } = montar(cambios);
  fireEvent.click(boton("+ Añadir"));
  const dialogo = await screen.findByRole("dialog");
  const campo = await within(dialogo).findByLabelText("Buscar licitaciones");
  return { rerender, dialogo, campo, editor: within(dialogo) };
}

describe("ScopeBar — editor del ámbito", () => {
  it("«+ Añadir» abre el editor con los controles que había sueltos en la barra", async () => {
    const { editor } = await abrirEditor();
    for (const etiqueta of [
      "Fecha desde",
      "Fecha hasta",
      "Añadir comunidad autónoma al ámbito",
      "Filtrar por tecnología",
    ]) {
      expect(editor.getByLabelText(etiqueta)).toBeInTheDocument();
    }
  });

  // A las 00:30 de Madrid el día UTC es todavía ayer: «hasta hoy» salía ayer, y el
  // 1 de enero «Este año» quedaba invertido.
  it.each([
    ["Todo", "2026-11-16T00:30:00+01:00", { desde: null, hasta: null }],
    ["Últimos 7 días", "2026-11-16T00:30:00+01:00", { desde: "2026-11-09", hasta: "2026-11-16" }],
    ["Este año (YTD)", "2027-01-01T00:30:00+01:00", { desde: "2027-01-01", hasta: "2027-01-01" }],
  ])("el preset «%s» fija el rango completo con el día de Madrid (%s)", async (preset, ahora, rango) => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(ahora));
    const { editor } = await abrirEditor();
    fireEvent.click(editor.getByRole("button", { name: preset }));
    expect(setters.setRango).toHaveBeenCalledWith(rango);
  });

  it.each([
    ["marcar una CCAA la acumula sin perder las que ya estaban", ["Cataluña"], "false", ["Cataluña", "Madrid"]],
    ["desmarcar una CCAA ya seleccionada la quita", ["Madrid"], "true", []],
  ])("%s", async (_caso, ccaas, marcada, resultado) => {
    const { editor } = await abrirEditor({ filtros: { ccaas } });
    fireEvent.click(editor.getByLabelText("Añadir comunidad autónoma al ámbito"));
    const opcion = screen.getByRole("option", { name: "Madrid" });
    expect(opcion).toHaveAttribute("aria-selected", marcada);
    fireEvent.click(opcion);
    expect(setters.setCcaas).toHaveBeenCalledWith(resultado);
  });

  it("donde solo se acota por una parte, dice por qué no y dónde se puede", async () => {
    montar({ ruta: "/radar" });
    fireEvent.click(boton("+ Añadir"));
    expect(await screen.findByText(/no se acota por/)).toHaveTextContent(
      "Esta pantalla no se acota por búsqueda, periodo, comunidad, estado o importe.",
    );
    expect(screen.getByRole("link", { name: "ve a Licitaciones" })).toHaveAttribute("href", "/detalle");
  });

  it("donde se aplica el ámbito entero no dice nada, aunque falten los filtros propios del listado", async () => {
    const { editor } = await abrirEditor();
    expect(editor.queryByText(/no se acota por/)).not.toBeInTheDocument();
  });

  it("al cambiar de pantalla el editor se cierra: la barra no se desmonta", async () => {
    const { rerender } = await abrirEditor();
    ver({ ruta: "/detalle" });
    rerender(<ScopeBar />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("sin filtros activos no ofrece limpiar el ámbito", async () => {
    const { editor } = await abrirEditor();
    expect(editor.queryByRole("button", { name: /Limpiar el ámbito/ })).not.toBeInTheDocument();
  });

  it("ofrece limpiar el ámbito cuando hay algo que limpiar", async () => {
    const { editor } = await abrirEditor({ params: { q: "sap" } });
    fireEvent.click(editor.getByRole("button", { name: /Limpiar el ámbito/ }));
    expect(setters.resetFilters).toHaveBeenCalled();
  });
});

// Escribir en la URL en cada tecla cambiaba la clave de todas las consultas con filtros.
describe("ScopeBar — búsqueda con espera", () => {
  async function abrirBuscador() {
    const abierto = await abrirEditor();
    // Solo `setTimeout`: el popover de Radix ya está abierto y no se toca.
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const teclear = (value: string) => fireEvent.change(abierto.campo, { target: { value } });
    return { ...abierto, teclear };
  }
  const pasan = (ms: number) => act(() => vi.advanceTimersByTime(ms));

  it("la búsqueda llega a la URL 300 ms después de la última tecla, no en cada una", async () => {
    const { campo, teclear } = await abrirBuscador();
    for (const texto of ["s", "sa", "sap"]) teclear(texto);
    expect(campo).toHaveValue("sap");

    pasan(299);
    expect(setters.setQ).not.toHaveBeenCalled();
    pasan(1);
    expect(setters.setQ).toHaveBeenCalledTimes(1);
    expect(setters.setQ).toHaveBeenCalledWith("sap");
  });

  it("Enter la aplica en el acto y no queda una segunda escritura pendiente", async () => {
    const { campo, teclear } = await abrirBuscador();
    teclear("obras");
    fireEvent.keyDown(campo, { key: "Enter" });
    expect(setters.setQ).toHaveBeenCalledWith("obras");

    pasan(1000);
    expect(setters.setQ).toHaveBeenCalledTimes(1);
  });

  it("cerrar el editor antes de que venza la espera no pierde lo tecleado", async () => {
    const { dialogo, teclear } = await abrirBuscador();
    teclear("sap");
    fireEvent.keyDown(dialogo, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    pasan(300);
    expect(setters.setQ).toHaveBeenCalledWith("sap");
  });

  it("si la búsqueda cambia fuera (deshacer, limpiar, un enlace), el campo se pone a su altura", async () => {
    const { rerender, teclear } = await abrirBuscador();
    teclear("sap");
    ver({ filtros: { q: "obras" } });
    rerender(<ScopeBar />);
    expect(within(screen.getByRole("dialog")).getByLabelText("Buscar licitaciones")).toHaveValue("obras");

    // Lo que se estaba tecleando no pisa el valor que llegó de fuera.
    pasan(1000);
    expect(setters.setQ).not.toHaveBeenCalled();
  });
});

// `/meta/filters` solo lo usa el editor, que casi nunca se abre.
describe("ScopeBar — catálogo de filtros bajo demanda", () => {
  it.each([
    ["al acercar el puntero", (anadir: HTMLElement) => fireEvent.pointerEnter(anadir)],
    ["al llegar con el teclado", (anadir: HTMLElement) => act(() => anadir.focus())],
  ])("no lo pide al montar la barra; lo adelanta %s a «+ Añadir»", (_caso, llegar) => {
    montar();
    expect(estado.metaEnabled).toBe(false);
    llegar(boton("+ Añadir"));
    expect(estado.metaEnabled).toBe(true);
  });

  it("lo pide al abrir el editor, y queda pedido al cerrarlo", async () => {
    const { dialogo } = await abrirEditor();
    expect(estado.metaEnabled).toBe(true);
    fireEvent.keyDown(dialogo, { key: "Escape" });
    expect(estado.metaEnabled).toBe(true);
  });

  it("lo pide ya si un chip de procedimiento necesita su etiqueta", () => {
    // Sin el catálogo el chip enseñaría el código CODICE en vez del nombre.
    montar({ ruta: "/detalle", params: { procedimiento: "1" }, filtros: { procedimientos: ["1"] } });
    expect(estado.metaEnabled).toBe(true);
  });
});
