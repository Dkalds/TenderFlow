/**
 * Renovaciones: los totales son del servidor y no de las filas (ADR-014 §2), lo que ya
 * es tuyo no se ofrece anticipar, y el corte se enlaza sin navegar.
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import type { RenovacionRow } from "../../_hooks/use-renovaciones";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

// `useFilters` lee la URL con nuqs, que pide su adaptador; aquí la lee del mismo doble
// de navegación que el resto de la vista.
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

const rol = vi.hoisted(() => ({ puedeEscribir: true }));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (estado: unknown) => unknown) => selector({ setActiveOrganizationId: vi.fn() }),
  usePuedeEscribir: () => rol.puedeEscribir,
}));

/** Sin resolver la organización, las dos consultas del cruce no tienen datos. */
const propias = vi.hoisted(() => ({
  cartera: undefined as { licitacion_id: string }[] | undefined,
  pursuits: undefined as Map<string, number> | undefined,
}));
vi.mock("@/hooks/use-cartera", () => ({ useCartera: () => ({ data: propias.cartera }) }));
vi.mock("@/hooks/use-pursuits", () => ({
  useLicitacionesConPursuit: () => ({ data: propias.pursuits }),
  useCreatePursuit: () => ({ mutateAsync: vi.fn() }),
}));

/** En jsdom `TableVirtuoso` mide 0×0 y no pinta filas: este doble cumple su contrato sin virtualizar. */
type Contenedor = React.ComponentType<React.PropsWithChildren>;
interface VirtuosoFalso {
  data: RenovacionRow[];
  context: object;
  components: Record<"Table" | "TableHead" | "TableBody", Contenedor> & {
    TableRow: React.ComponentType<React.PropsWithChildren<{ item: RenovacionRow; context: object }>>;
  };
  fixedHeaderContent: () => React.ReactNode;
  itemContent: (index: number, item: RenovacionRow) => React.ReactNode;
}
vi.mock("react-virtuoso", () => ({
  TableVirtuoso: ({ data, context, components, fixedHeaderContent, itemContent }: VirtuosoFalso) => (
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
import { RenovacionesCartera } from "../renovaciones/renovaciones-cartera";
import { irA, router } from "@/test/navegacion-superficial";

const fila = (licitacionId: string, titulo: string) => ({
  licitacion_id: licitacionId,
  titulo,
  empresa: "OTRA CONSULTORA SA",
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
  retencion_model_version: 3 as number | null,
  url: null,
  ccaa: "Madrid",
});

const FILAS = [
  fila("EXP-PROPIO", "Mantenimiento SAP del hospital"),
  fila("EXP-ANTICIPADO", "Soporte SAP del ayuntamiento"),
  fila("EXP-AJENO", "Evolutivo SAP de la diputación"),
];

/** Los del dataset completo: si alguien los deriva de las tres filas, la pantalla cae a 3. */
const TOTALES = {
  contratos_venciendo: 4812,
  importe_en_juego: 912_000_000,
  importe_alto_riesgo: 410_000_000,
  calientes: 77,
  // Distinto del de producción: la pantalla tiene que usar el que le llega.
  riesgo_alto: 0.5,
};

function servir({ items = FILAS, totales = TOTALES as typeof TOTALES | null } = {}) {
  fetchWithAuth.mockImplementation(async (url: string) =>
    url.includes("/resumen") ? { months_ahead: 6, totales, items: [] } : { months_ahead: 6, items },
  );
}

const pintar = () => render(<RenovacionesView />, { wrapper: conProveedores() });
const query = () => new URLSearchParams(window.location.search);
const anticipar = () => screen.getAllByRole("button", { name: /^Anticipar la renovación de / });

beforeEach(() => {
  irA("/mi-pipeline?vista=renovaciones");
  servir();
});

afterEach(() => {
  vi.useRealTimers();
  rol.puedeEscribir = true;
  propias.cartera = undefined;
  propias.pursuits = undefined;
});

describe("Renovaciones — totales y tabla", () => {
  it("pinta «…» mientras no llega el resumen, y luego sus totales, no el tamaño de la página", async () => {
    pintar();
    expect(screen.getAllByText("…")).toHaveLength(2);
    expect(screen.queryByText("0")).not.toBeInTheDocument();

    // Una vez, en el titular: la tira de cifras no lo repite.
    expect(await screen.findByText("4812")).toBeInTheDocument();
    expect(screen.getByText("77")).toBeInTheDocument();
    expect(screen.queryByText("3")).not.toBeInTheDocument();
    expect(await screen.findByText(/^Todos los que vencen en la ventana/)).toBeInTheDocument();
  });

  it("con el tope de filas avisa de que no son todas", async () => {
    servir({ items: Array.from({ length: 200 }, (_, i) => fila(`EXP-${i}`, `Contrato ${i}`)) });
    pintar();
    await screen.findByText("Contrato 199");
    expect(screen.getByText(/^Los 200 contratos más accionables.*No son todos los que vencen/)).toBeInTheDocument();
  });

  it("dice una vez que la fecha es calculada y marca solo la publicada; el plazo, con palabras", async () => {
    // Al mediodía de España, para que el día no dependa de la hora a la que corre el test.
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-30T11:00:00Z") });
    const conFecha = (id: string, fecha: string, origen: string) => ({
      ...fila(id, `Contrato ${id}`),
      fecha_fin_efectiva: fecha,
      fecha_fin_origen: origen,
    });
    servir({
      items: [
        conFecha("A", "2026-12-30", "estimada_inicio"),
        conFecha("B", "2026-12-31", "estimada_adjudicacion"),
        conFecha("C", "2027-01-20", "real"),
      ],
    });
    pintar();

    expect(await screen.findByText("hoy")).not.toHaveClass("text-muted-foreground");
    expect(screen.getByText("mañana")).toBeInTheDocument();
    // A tres semanas ya no aprieta: sin color.
    expect(screen.getByText("en 21 días")).toHaveClass("text-muted-foreground");
    expect(screen.queryByText("estimada")).toBeNull();
    expect(screen.getAllByText("publicada")).toHaveLength(1);
    expect(screen.getByText(/La fecha se calcula con la duración del contrato/)).toBeInTheDocument();
  });

  it("la lista va antes que la cartera por empresa", async () => {
    pintar();
    const lista = await screen.findByText("Contratos que vencen");
    const cartera = screen.getByText("Cartera en juego por empresa");
    expect(lista.compareDocumentPosition(cartera)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("rotula el KPI y marca las filas con el corte de riesgo del servidor", async () => {
    servir({
      items: [
        { ...FILAS[0], riesgo_cambio: 0.5 },
        { ...FILAS[1], riesgo_cambio: 0.49 },
      ],
    });
    pintar();

    expect(await screen.findByText("Riesgo de cambio ≥ 50%")).toBeInTheDocument();
    expect(await screen.findByText("50%")).toHaveClass("text-destructive");
    expect(screen.getByText("49%")).not.toHaveClass("text-destructive");
  });

  it.each([
    [3, "Estimación del modelo de retención (v3)"],
    [null, "Estimación histórica: cuánto cambian de proveedor los contratos parecidos"],
  ])("con versión de modelo %s dice que el riesgo es «%s»", async (version, texto) => {
    servir({ items: [{ ...FILAS[0], retencion_model_version: version }] });
    pintar();

    fireEvent.pointerMove(await screen.findByText(/^70\s*%$/), { pointerType: "mouse" });
    expect(await screen.findByRole("tooltip")).toHaveTextContent(texto);
  });
});

describe("Renovaciones — la cartera en juego no se da por vacía mientras carga ni si falla", () => {
  const VACIO = "Ninguna empresa con contratos que venzan en esta ventana";
  const esqueleto = () => document.querySelector('[data-slot="skeleton"]');

  it("cargando", () => {
    render(<RenovacionesCartera meses="6" topCartera={[]} isLoading />);

    expect(screen.getByText("Cartera en juego por empresa")).toBeInTheDocument();
    expect(esqueleto()).toBeInTheDocument();
    expect(screen.queryByText(VACIO)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("con error, que además se puede reintentar", () => {
    const onRetry = vi.fn();
    const error = new Error("Resumen no disponible");
    render(<RenovacionesCartera meses="12" topCartera={[]} isLoading={false} error={error} onRetry={onRetry} />);

    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo cargar la cartera en juego");
    expect(alerta).toHaveTextContent("Resumen no disponible");
    expect(screen.queryByText(VACIO)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("solo lo dice cuando el resumen terminó sin error y sin datos", () => {
    render(<RenovacionesCartera meses="6" topCartera={[]} isLoading={false} error={null} />);

    expect(screen.getByRole("status")).toHaveTextContent(VACIO);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(esqueleto()).not.toBeInTheDocument();
  });
});

describe("Renovaciones — lo que ya es tuyo", () => {
  it("una fila en cartera se marca y no ofrece «Anticipar»", async () => {
    propias.cartera = [{ licitacion_id: "EXP-PROPIO" }];
    propias.pursuits = new Map([["EXP-ANTICIPADO", 1]]);
    pintar();

    await screen.findByText("En tu cartera");
    expect(screen.getByText("Anticipada")).toBeInTheDocument();

    // El CTA sobrevive sólo para el contrato ajeno, y se nombra por su fila.
    expect(anticipar()).toHaveLength(1);
    expect(anticipar()[0]).toHaveAccessibleName(/Evolutivo SAP de la diputación/);

    // Y el cruce no toca los totales: siguen siendo los del resumen.
    expect(screen.getByText("4812")).toBeInTheDocument();
  });

  it("sin cruce disponible todas las filas vuelven a ofrecer «Anticipar»", async () => {
    pintar();
    await waitFor(() => expect(anticipar()).toHaveLength(FILAS.length));
    expect(screen.queryByText("En tu cartera")).not.toBeInTheDocument();
  });

  it("con el rol de solo lectura se leen, y ninguna ofrece «Anticipar»", async () => {
    rol.puedeEscribir = false;
    pintar();
    await screen.findByText("Evolutivo SAP de la diputación");
    expect(screen.queryByRole("button", { name: /^Anticipar la renovación/ })).toBeNull();
  });
});

describe("Renovaciones — el segmento de una regla (CU-43)", () => {
  /** Los criterios que la vista y la regla llaman igual. */
  const COMUNES = {
    q: "mantenimiento",
    tecnologia: "SAP",
    ccaa: "Andalucía",
    provincia: "Sevilla",
    procedimiento: "1",
    cpv: "722",
    organo: "Junta de Andalucía, Hacienda",
    tipo_contrato: "2",
  };
  /** Lo que escribe `Segmento.ruta` para una regla con todos sus criterios. */
  const ENLACE_DEL_AVISO =
    "/mi-pipeline?vista=renovaciones&meses=12&q=mantenimiento&tecnologia=SAP&ccaa=Andaluc%C3%ADa&provincia=Sevilla" +
    "&procedimiento=1&importe_min=100000&importe_max=500000&cpv=722&organo=Junta+de+Andaluc%C3%ADa%2C+Hacienda&tipo_contrato=2";

  /** La query de la última petición a cada una de las dos rutas. */
  function pedidas() {
    const urls = fetchWithAuth.mock.calls.map(([url]) => new URL(String(url), "http://api"));
    const de = (path: string) => urls.filter((u) => u.pathname.endsWith(path)).at(-1)?.searchParams;
    return { lista: de("/renovaciones"), resumen: de("/resumen") };
  }

  const enlace = () => screen.queryByRole("link", { name: "Avisarme de este segmento" });
  function prefillDelEnlace(): unknown {
    const url = new URL(enlace()!.getAttribute("href")!, "http://web");
    expect(url.pathname).toBe("/mi-watchlist");
    return JSON.parse(url.searchParams.get("prefill")!);
  }

  it("el enlace del aviso filtra la lista y los totales, y vuelve a la regla, con todos los criterios", async () => {
    irA(ENLACE_DEL_AVISO);
    pintar();

    await waitFor(() => expect(pedidas().resumen).toBeDefined());
    const criterios = { ...COMUNES, months: "12", min_importe: "100000", max_importe: "500000" };
    expect(Object.fromEntries(pedidas().resumen!)).toEqual(criterios);
    expect(Object.fromEntries(pedidas().lista!)).toEqual({ ...criterios, order_by: "score", limit: "200" });
    expect(screen.getByText(/importe que se filtra es el adjudicado, sin IVA/)).toBeInTheDocument();
    expect(prefillDelEnlace()).toEqual({ ...COMUNES, importe_min: "100000", importe_max: "500000" });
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

  it("lo que una regla no guarda se dice en vez de recortarse", () => {
    irA("/mi-pipeline?vista=renovaciones&tecnologia=SAP&ccaa=Madrid,Galicia&procedimiento=1,9");
    pintar();

    expect(prefillDelEnlace()).toEqual({ tecnologia: "SAP" });
    expect(
      screen.getByText(/no guarda «Madrid o Galicia», «Abierto o Abierto simplificado»: avisaría también/),
    ).toBeInTheDocument();
  });

  it.each([
    [
      "si no queda nada que guardar, dice qué falta",
      "&tecnologia=SAP,CLOUD_INFRA",
      /«SAP o Infraestructura, cloud y redes»: deja un solo valor/,
    ],
    ["sin filtros, explica cómo acotar", "", /Filtra por tecnología, comunidad o importe/],
  ])("no ofrece una regla vacía: %s", (_caso, filtros, texto) => {
    irA(`/mi-pipeline?vista=renovaciones${filtros}`);
    pintar();
    expect(enlace()).toBeNull();
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("un segmento sin vencimientos lo dice y deja quitar todos los filtros", async () => {
    servir({ items: [], totales: null });
    irA("/mi-pipeline?vista=renovaciones&meses=12&tecnologia=SAP&cpv=722");
    pintar();

    await screen.findByText("Ningún contrato de este segmento vence en esta ventana");
    fireEvent.click(screen.getByRole("button", { name: "Quitar los filtros" }));
    expect(query().toString()).toBe("vista=renovaciones&meses=12&tecnologia=SAP");
    expect(resetFilters).toHaveBeenCalledOnce();
  });

  it("si la API rechaza un filtro de la URL, el error deja quitarlo", async () => {
    fetchWithAuth.mockRejectedValue(new Error("422"));
    irA("/mi-pipeline?vista=renovaciones&cpv=esto-no-es-un-cpv");
    pintar();

    await screen.findByText("No se pudieron cargar las renovaciones");
    expect(screen.getByRole("button", { name: "Quitar el filtro CPV: esto-no-es-un-cpv" })).toBeInTheDocument();
  });
});

describe("Renovaciones — el corte es enlazable", () => {
  it("siembra el horizonte desde la URL y pide esa ventana", async () => {
    irA("/mi-pipeline?vista=renovaciones&meses=24");
    pintar();

    await waitFor(() => expect(fetchWithAuth.mock.calls.some(([url]) => String(url).includes("months=24"))).toBe(true));
    // Lo que ya está en la URL no se reescribe: ni por el router ni a mano.
    expect(router.replace).not.toHaveBeenCalled();
    expect(window.location.search).toBe("?vista=renovaciones&meses=24");
  });

  it("siembra la búsqueda local desde su propio parámetro, no desde `q`", async () => {
    irA("/mi-pipeline?vista=renovaciones&renovacion_q=diputación");
    pintar();

    // Filtra sobre las filas ya servidas; `q` es el ámbito global y no puede significar esto.
    await waitFor(() => expect(anticipar()).toHaveLength(1));
    expect(screen.getByRole("searchbox")).toHaveValue("diputación");
  });

  it("escribir en la búsqueda la lleva a la URL sin navegar, pasada la pausa", async () => {
    const entradas = window.history.length;
    pintar();

    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "diputación" } });

    expect(query().has("renovacion_q")).toBe(false);
    await waitFor(() => expect(query().get("renovacion_q")).toBe("diputación"));
    // Con el router, cada pausa sería una petición RSC.
    expect(router.replace).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
    expect(query().get("vista")).toBe("renovaciones");
    expect(window.history.length).toBe(entradas);
  });
});
