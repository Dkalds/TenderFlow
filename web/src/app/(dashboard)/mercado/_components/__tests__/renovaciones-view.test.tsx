import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { RenovacionRow } from "../../_hooks/use-renovaciones";

/** El `context` que `renovaciones-lista.tsx` le pasa a cada fila. */
interface RenovacionesRowContext {
  onRowActivate: (licitacionId: string) => void;
}

/**
 * Lo que fija este suite de la vista Renovaciones de Mercado:
 *
 * 1. **Los cuatro totales salen del resumen del servidor**, no de las filas.
 *    El fixture los hace incompatibles a propósito —miles de contratos y
 *    millones de euros frente a tres filas— porque el fallo que ADR-014 §2
 *    prohíbe no se ve cuando los dos números coinciden: sumar la página
 *    servida daría un número más pequeño con pinta de total.
 * 2. **Una fila que ya es tuya no ofrece «Anticipar»**. El cruce con la
 *    cartera y con las oportunidades abiertas es fila a fila y sólo decide qué
 *    se pinta en la última celda; de él no sale ningún total, y este test lo
 *    comprueba de las dos formas: la marca aparece en su fila y los KPIs no se
 *    mueven por ella.
 * 3. **Sin cruce disponible, la tabla no se bloquea**: si las dos consultas de
 *    organización no han resuelto, todas las filas vuelven a ofrecer el CTA.
 * 4. **El corte es enlazable sin navegar**: la ventana y la búsqueda se siembran
 *    desde la URL y vuelven a ella con `history.replaceState`, no con el
 *    router. Era una petición RSC por cada pausa de 300 ms al escribir.
 * 5. **El enlace del aviso filtra lo que dice**: todos los criterios de la regla
 *    llegan a la lista y a los totales, los que la barra no enseña se ven aquí y
 *    se pueden quitar, y de la vista se vuelve a la regla con los mismos.
 */

// URL de jsdom y el doble de `next/navigation` que la lee como Next.
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

// `useFilters` lee la URL con nuqs, que pide su adaptador; aquí la lee del mismo
// doble de navegación que el resto de la vista.
const resetFilters = vi.hoisted(() => vi.fn());
vi.mock("@/lib/filters", async () => {
  const { useSearchParams } = await import("@/test/navegacion-superficial");
  const lista = (valor: string | null) => (valor ? valor.split(",") : []);
  const numero = (valor: string | null) => (valor ? Number(valor) : null);
  return {
    useFilters: () => {
      const url = useSearchParams();
      return {
        q: url.get("q") ?? "",
        ccaas: lista(url.get("ccaa")),
        tecnologias: lista(url.get("tecnologia")),
        provincias: lista(url.get("provincia")),
        procedimientos: lista(url.get("procedimiento")),
        importeMin: numero(url.get("importe_min")),
        importeMax: numero(url.get("importe_max")),
        resetFilters,
      };
    },
  };
});
vi.mock("@/hooks/use-meta-filters", () => ({
  useMetaFilters: (pedido: boolean) => ({
    data: pedido
      ? {
          tipo_contrato: [{ codigo: "2", etiqueta: "Servicios", descripcion: "" }],
          procedimiento: [
            { codigo: "1", etiqueta: "Abierto", descripcion: "" },
            { codigo: "9", etiqueta: "Abierto simplificado", descripcion: "" },
          ],
        }
      : undefined,
  }),
}));

vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (estado: unknown) => unknown) =>
    selector({ setActiveOrganizationId: vi.fn() }),
}));

const propias = vi.hoisted(() => ({
  cartera: [] as { licitacion_id: string }[] | undefined,
  pursuits: undefined as { items?: { licitacion_id: string }[] } | undefined,
}));
vi.mock("@/hooks/use-cartera", () => ({ useCartera: () => ({ data: propias.cartera }) }));
vi.mock("@/hooks/use-pursuits", () => ({
  useLicitacionesConPursuit: () => ({
    data: propias.pursuits && new Map(propias.pursuits.items?.map((p, id) => [p.licitacion_id, id])),
  }),
  useCreatePursuit: () => ({ mutateAsync: vi.fn() }),
}));

// Recharts en jsdom mide 0×0: el ranking por empresa no es el sujeto de este
// suite y sólo añadiría ruido y tiempo.
vi.mock("../renovaciones/renovaciones-cartera", () => ({
  RenovacionesCartera: () => null,
}));

/**
 * `TableVirtuoso` no pinta una sola fila en jsdom: mide el viewport y ahí todo
 * vale 0×0, así que su `tbody` sale vacío y no habría nada que afirmar sobre
 * las filas. El doble monta **el mismo contrato** —el mapa `components`, el
 * `fixedHeaderContent`, el `itemContent` y el `context` que la lista le pasa—
 * sin virtualizar, que es justo lo que no se está probando aquí.
 */
interface VirtuosoFalso {
  data: RenovacionRow[];
  context: RenovacionesRowContext;
  components: {
    Table: React.ComponentType<React.PropsWithChildren>;
    TableHead: React.ComponentType<React.PropsWithChildren>;
    TableBody: React.ComponentType<React.PropsWithChildren>;
    TableRow: React.ComponentType<
      React.PropsWithChildren<{ item: RenovacionRow; context: RenovacionesRowContext }>
    >;
  };
  fixedHeaderContent: () => React.ReactNode;
  itemContent: (index: number, item: RenovacionRow) => React.ReactNode;
}
vi.mock("react-virtuoso", () => ({
  TableVirtuoso: ({
    data,
    context,
    components,
    fixedHeaderContent,
    itemContent,
  }: VirtuosoFalso) => (
    <components.Table>
      <components.TableHead>{fixedHeaderContent()}</components.TableHead>
      <components.TableBody>
        {data.map((item, index) => (
          <components.TableRow key={item.licitacion_id} item={item} context={context}>
            {itemContent(index, item)}
          </components.TableRow>
        ))}
      </components.TableBody>
    </components.Table>
  ),
}));

const fetchWithAuth = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));

import RenovacionesView from "../renovaciones-view";
import { irA, router } from "@/test/navegacion-superficial";

function query(): URLSearchParams {
  return new URLSearchParams(window.location.search);
}

/** Tres contratos que vencen; ninguno de ellos suma lo que dicen los KPIs. */
const FILAS = [
  fila("EXP-PROPIO", "Mantenimiento SAP del hospital", "TU EMPRESA SL"),
  fila("EXP-ANTICIPADO", "Soporte SAP del ayuntamiento", "OTRA CONSULTORA SA"),
  fila("EXP-AJENO", "Evolutivo SAP de la diputación", "TERCERA INTEGRADORA SL"),
];

function fila(licitacionId: string, titulo: string, empresa: string) {
  return {
    licitacion_id: licitacionId,
    titulo,
    empresa,
    empresa_id: null,
    es_ute: 0,
    organo_contratacion: "ÓRGANO X",
    importe_adjudicado: 1_000_000,
    riesgo_cambio: 0.7,
    dias_restantes: 30,
    fecha_fin_efectiva: "2026-12-31",
    fecha_fin_origen: "real",
    fecha_fin_con_prorroga: null,
    prorroga_meses: null,
    retencion_model_version: 3,
    url: null,
    ccaa: "Madrid",
    cpv: null,
    duracion_unidad: null,
    duracion_valor: null,
    fecha_adjudicacion: null,
  };
}

/**
 * Totales del dataset completo: 4812 contratos, no las tres filas servidas.
 * Si alguien vuelve a derivarlos de `items`, los números de pantalla caen a 3.
 */
const TOTALES = {
  contratos_venciendo: 4812,
  importe_en_juego: 912_000_000,
  importe_alto_riesgo: 410_000_000,
  calientes: 77,
  // Distinto del de producción: la pantalla tiene que usar el que le llega.
  riesgo_alto: 0.5,
};

function pintar() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RenovacionesView />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

// La implementación se vuelve a poner en cada test y no una sola vez al cargar
// el módulo: así el `clearAllMocks` de abajo no puede dejar el `fetch` mudo si
// alguien lo cambia por un `resetAllMocks`.
beforeEach(() => {
  irA("/mercado?vista=renovaciones");
  fetchWithAuth.mockImplementation((url: string) =>
    Promise.resolve(
      url.includes("/resumen")
        ? { months_ahead: 6, totales: TOTALES, items: [] }
        : { items: FILAS, total: FILAS.length },
    ),
  );
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  propias.cartera = [];
  propias.pursuits = undefined;
});

describe("Renovaciones — los totales son del servidor", () => {
  it("pinta los totales del resumen y no el tamaño de la página servida", async () => {
    pintar();

    // 4812 contratos con 3 filas en la tabla: el KPI describe la ventana
    // entera, que es lo que el endpoint de resumen calcula. Dos veces: el
    // titular dice la misma cifra.
    expect(await screen.findAllByText("4812")).toHaveLength(2);
    expect(screen.getByText("77")).toBeInTheDocument();
    expect(screen.queryByText("3")).not.toBeInTheDocument();
  });

  it("mientras el resumen no llega pinta «…», nunca ceros", () => {
    pintar();
    expect(screen.getAllByText("…")).toHaveLength(4);
    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });
});

describe("Renovaciones — la tabla dice si está entera", () => {
  it("con menos filas que el tope son todas, y con el tope se avisa del recorte", async () => {
    pintar();
    expect(await screen.findByText(/^Todos los que vencen en la ventana/)).toBeInTheDocument();
    cleanup();

    const llena = Array.from({ length: 200 }, (_, i) => fila(`EXP-${i}`, `Contrato ${i}`, "EMPRESA SL"));
    fetchWithAuth.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes("/resumen") ? { months_ahead: 6, totales: TOTALES, items: [] } : { months_ahead: 6, items: llena },
      ),
    );
    pintar();
    await screen.findByText("Contrato 199");
    expect(screen.getByText(/^Los 200 contratos más accionables.*No son todos los que vencen/)).toBeInTheDocument();
  });
});

describe("Renovaciones — qué riesgo es alto", () => {
  it("rotula el KPI y marca las filas con el corte del servidor", async () => {
    fetchWithAuth.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes("/resumen")
          ? { months_ahead: 6, totales: TOTALES, items: [] }
          : {
              items: [
                { ...FILAS[0], riesgo_cambio: 0.5 },
                { ...FILAS[1], riesgo_cambio: 0.49 },
              ],
              months_ahead: 6,
            },
      ),
    );
    pintar();

    expect(await screen.findByText("Riesgo de cambio ≥ 50%")).toBeInTheDocument();
    expect(await screen.findByText("50%")).toHaveClass("text-destructive");
    expect(screen.getByText("49%")).not.toHaveClass("text-destructive");
  });
});

describe("Renovaciones — de dónde sale el riesgo", () => {
  it.each([
    [3, "Estimación del modelo de retención (v3)"],
    [null, "Estimación histórica: cuánto cambian de proveedor los contratos parecidos"],
  ])("con versión %s dice «%s»", async (version, texto) => {
    fetchWithAuth.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes("/resumen")
          ? { months_ahead: 6, totales: TOTALES, items: [] }
          : { items: [{ ...FILAS[0], retencion_model_version: version }], total: 1 },
      ),
    );
    pintar();

    fireEvent.pointerMove(await screen.findByText(/^70\s*%$/), { pointerType: "mouse" });
    expect(await screen.findByRole("tooltip")).toHaveTextContent(texto);
  });
});

describe("Renovaciones — lo que ya es tuyo", () => {
  it("una fila en cartera se marca y no ofrece «Anticipar»", async () => {
    propias.cartera = [{ licitacion_id: "EXP-PROPIO" }];
    propias.pursuits = { items: [{ licitacion_id: "EXP-ANTICIPADO" }] };
    pintar();

    await screen.findByText("En tu cartera");
    expect(screen.getByText("Anticipada")).toBeInTheDocument();

    // El CTA sobrevive sólo para el contrato ajeno, y se nombra por su fila.
    const anticipar = screen.getAllByRole("button", { name: /^Anticipar la renovación de / });
    expect(anticipar).toHaveLength(1);
    expect(anticipar[0]).toHaveAccessibleName(/Evolutivo SAP de la diputación/);

    // Y el cruce no toca los KPIs: siguen siendo los del resumen.
    expect(screen.getAllByText("4812")).toHaveLength(2);
  });

  it("sin cruce disponible todas las filas vuelven a ofrecer «Anticipar»", async () => {
    // Es la degradación de una organización sin resolver: las dos consultas
    // están deshabilitadas y `data` es `undefined`.
    propias.cartera = undefined;
    propias.pursuits = undefined;
    pintar();

    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: /^Anticipar la renovación de / })).toHaveLength(
        FILAS.length,
      ),
    );
    expect(screen.queryByText("En tu cartera")).not.toBeInTheDocument();
  });
});

describe("Renovaciones — el segmento de una regla (CU-43)", () => {
  /** Lo que escribe `Segmento.ruta` para una regla con todos sus criterios. */
  const ENLACE_DEL_AVISO =
    "/mercado?vista=renovaciones&meses=12&q=mantenimiento&tecnologia=SAP&ccaa=Andaluc%C3%ADa&provincia=Sevilla" +
    "&procedimiento=1&importe_min=100000&importe_max=500000&cpv=722&organo=Junta+de+Andaluc%C3%ADa%2C+Hacienda&tipo_contrato=2";

  /** La query de la última petición a cada una de las dos rutas. */
  function pedidas() {
    const urls = fetchWithAuth.mock.calls.map(([url]) => new URL(String(url), "http://api"));
    const de = (path: string) => urls.filter((u) => u.pathname.endsWith(path)).at(-1)?.searchParams;
    return { lista: de("/renovaciones"), resumen: de("/resumen") };
  }

  function prefillDelEnlace(): unknown {
    const enlace = screen.getByRole("link", { name: "Avisarme de este segmento" });
    const url = new URL(enlace.getAttribute("href")!, "http://web");
    expect(url.pathname).toBe("/mi-watchlist");
    return JSON.parse(url.searchParams.get("prefill")!);
  }

  it("el enlace del aviso filtra la lista y los totales por todos los criterios", async () => {
    irA(ENLACE_DEL_AVISO);
    pintar();

    await waitFor(() => expect(pedidas().resumen).toBeDefined());
    const criterios = {
      months: "12",
      q: "mantenimiento",
      tecnologia: "SAP",
      ccaa: "Andalucía",
      provincia: "Sevilla",
      procedimiento: "1",
      min_importe: "100000",
      max_importe: "500000",
      cpv: "722",
      organo: "Junta de Andalucía, Hacienda",
      tipo_contrato: "2",
    };
    expect(Object.fromEntries(pedidas().resumen!)).toEqual(criterios);
    expect(Object.fromEntries(pedidas().lista!)).toEqual({ ...criterios, order_by: "score", limit: "200" });
    expect(screen.getByText(/importe que se filtra es el adjudicado, sin IVA/)).toBeInTheDocument();
  });

  it("los criterios que la barra no tiene se ven y se quitan de uno en uno", async () => {
    irA(ENLACE_DEL_AVISO);
    pintar();

    expect(screen.getByRole("button", { name: "Quitar el filtro CPV: 722" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Quitar el filtro Tipo de contrato: Servicios" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Quitar el filtro Órgano: Junta de Andalucía, Hacienda" }));

    await waitFor(() => expect(pedidas().resumen?.has("organo")).toBe(false));
    expect(query().has("organo")).toBe(false);
    expect(query().get("cpv")).toBe("722");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("«Avisarme de este segmento» lleva los mismos criterios al alta de la regla", async () => {
    irA(ENLACE_DEL_AVISO);
    pintar();

    expect(prefillDelEnlace()).toEqual({
      q: "mantenimiento",
      tecnologia: "SAP",
      ccaa: "Andalucía",
      provincia: "Sevilla",
      procedimiento: "1",
      importe_min: "100000",
      importe_max: "500000",
      cpv: "722",
      organo: "Junta de Andalucía, Hacienda",
      tipo_contrato: "2",
    });
  });

  it("lo que una regla no guarda se dice en vez de recortarse", () => {
    irA("/mercado?vista=renovaciones&tecnologia=SAP&ccaa=Madrid,Galicia&procedimiento=1,9");
    pintar();

    expect(prefillDelEnlace()).toEqual({ tecnologia: "SAP" });
    expect(
      screen.getByText(/no guarda «Madrid o Galicia», «Abierto o Abierto simplificado»: avisaría también/),
    ).toBeInTheDocument();
  });

  it("si no queda nada que guardar, no ofrece el aviso y dice qué falta", () => {
    irA("/mercado?vista=renovaciones&tecnologia=SAP,CLOUD_INFRA");
    pintar();

    expect(screen.queryByRole("link", { name: "Avisarme de este segmento" })).toBeNull();
    expect(
      screen.getByText(/«SAP o Infraestructura, cloud y redes»: deja un solo valor/),
    ).toBeInTheDocument();
  });

  it("sin filtros no hay segmento: explica cómo acotar en vez de ofrecer una regla vacía", () => {
    pintar();
    expect(screen.queryByRole("link", { name: "Avisarme de este segmento" })).toBeNull();
    expect(screen.getByText(/Filtra por tecnología, comunidad o importe/)).toBeInTheDocument();
  });

  it("un segmento sin vencimientos lo dice y deja quitar todos los filtros", async () => {
    fetchWithAuth.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes("/resumen") ? { months_ahead: 6, totales: null, items: [] } : { items: [], total: 0 },
      ),
    );
    irA("/mercado?vista=renovaciones&meses=12&tecnologia=SAP&cpv=722");
    pintar();

    await screen.findByText("Ningún contrato de este segmento vence en esta ventana");
    fireEvent.click(screen.getByRole("button", { name: "Quitar los filtros" }));
    expect(query().toString()).toBe("vista=renovaciones&meses=12&tecnologia=SAP");
    expect(resetFilters).toHaveBeenCalledOnce();
  });

  it("si la API rechaza un filtro de la URL, el error deja quitarlo", async () => {
    fetchWithAuth.mockRejectedValue(new Error("422"));
    irA("/mercado?vista=renovaciones&cpv=esto-no-es-un-cpv");
    pintar();

    await screen.findByText("No se pudieron cargar las renovaciones");
    expect(screen.getByRole("button", { name: "Quitar el filtro CPV: esto-no-es-un-cpv" })).toBeInTheDocument();
  });
});

describe("Renovaciones — el corte es enlazable", () => {
  it("siembra el horizonte desde la URL y pide esa ventana", async () => {
    irA("/mercado?vista=renovaciones&meses=24");
    pintar();

    await waitFor(() =>
      expect(fetchWithAuth.mock.calls.some(([url]) => String(url).includes("months=24"))).toBe(true),
    );
    // Lo que ya está en la URL no se reescribe: ni por el router ni a mano.
    expect(router.replace).not.toHaveBeenCalled();
    expect(window.location.search).toBe("?vista=renovaciones&meses=24");
  });

  it("siembra la búsqueda local desde su propio parámetro, no desde `q`", async () => {
    irA("/mercado?renovacion_q=diputación");
    pintar();

    // Filtra sobre las filas ya servidas: queda la que casa y desaparecen las
    // otras dos. `q` es el ámbito global y no puede significar esto.
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: /^Anticipar la renovación de / })).toHaveLength(1),
    );
    expect(screen.getByRole("searchbox")).toHaveValue("diputación");
  });

  it("escribir en la búsqueda la lleva a la URL sin navegar, pasada la pausa", async () => {
    const entradas = window.history.length;
    pintar();

    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "diputación" } });

    // Con debounce: la URL no se toca a cada tecla, sino al pararse.
    expect(query().has("renovacion_q")).toBe(false);
    await waitFor(() => expect(query().get("renovacion_q")).toBe("diputación"));
    // Ni `replace` ni `push`: antes cada pausa era una petición RSC. El resto
    // del ámbito sigue ahí y el historial no crece.
    expect(router.replace).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
    expect(query().get("vista")).toBe("renovaciones");
    expect(window.history.length).toBe(entradas);
  });
});
