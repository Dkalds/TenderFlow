/**
 * CU-28 — «En juego» filtra en servidor y dice de qué universo habla.
 *
 * La API va doblada en `fetch` y los hooks son los de verdad: lo que se fija es
 * qué parámetros salen hacia `GET /pursuits` y qué dice la pantalla con lo que
 * vuelve.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { diaISOEnDias } from "@/lib/utils";
import { conPantalla } from "@/test/pantalla";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir as servirApi } from "@/test/respuesta-api";
import { DialogoCierreTablero } from "../_components/dialogo-cierre";
import { TableroAcciones } from "../_components/tablero-acciones";
import TableroView from "../_components/tablero-view";
import { useTablero } from "../_hooks/use-tablero";
import { FILTROS_VACIOS, SIN_RESPONSABLE, TOPE_TABLERO, type FiltrosTablero } from "../_lib/filtros-tablero";
import { oportunidad } from "./oportunidad";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
const rol = vi.hoisted(() => ({ activo: "member" }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
  useRolActivo: () => rol.activo,
  usePuedeEscribir: () => rol.activo !== "viewer",
}));

/** Una fila del listado, con plazo y responsable. */
const fila = (id: number, tender_title: string, cambios: Partial<Pursuit> = {}) =>
  oportunidad({
    id,
    licitacion_id: `EXP-${id}`,
    tender_title,
    tender_organo: `Órgano ${id}`,
    tender_deadline: `${diaISOEnDias(30)}T10:00:00Z`,
    responsible_user_id: 5,
    responsible_name: "Ana Ruiz",
    ...cambios,
  });

const METRICAS = {
  organization_id: 7,
  pipeline_value_eur: 500_000,
  pipeline_sin_importe: 0,
  prevision_trimestral: {},
  pursuits_won: 2,
  awarded_amount_eur: 0,
  oportunidades_por_estado: [
    { estado: "identified", n: 9, importe_eur: 4_000_000, sin_importe: 0, proximo_cierre: null },
    { estado: "go_no_go", n: 1, importe_eur: 250_000, sin_importe: 0, proximo_cierre: null },
    { estado: "won", n: 2, importe_eur: 0, sin_importe: 0, proximo_cierre: null },
    { estado: "lost", n: 3, importe_eur: 0, sin_importe: 0, proximo_cierre: null },
    { estado: "withdrawn", n: 1, importe_eur: 0, sin_importe: 0, proximo_cierre: null },
  ],
};

const servir = (items: Pursuit[], total = items.length, alMover?: () => unknown) =>
  servirApi((url, metodo) => {
    if (alMover && metodo === "PATCH") return alMover();
    if (url.startsWith("/api/v1/pursuits/metrics")) return METRICAS;
    if (url.startsWith("/api/v1/pursuits")) return { organization_id: 7, limit: 200, offset: 0, items, total };
    return url.startsWith("/api/v1/etiquetas/por-objeto") ? { por_objeto: {} } : [];
  });

/** Los parámetros de la última petición del listado, cuando haya salido. */
async function peticionDelListado(fetchMock: ReturnType<typeof servir>): Promise<URLSearchParams> {
  const listados = () => pedidas(fetchMock).filter((p) => /^GET \/api\/v1\/pursuits(\?|$)/.test(p));
  await waitFor(() => expect(listados().length).toBeGreaterThan(0));
  return new URLSearchParams(listados().at(-1)!.split("?")[1]);
}

function montar(filtros: Partial<FiltrosTablero> = {}) {
  const onLimpiar = vi.fn();
  const vista = (cambios: Partial<FiltrosTablero>) => (
    <TableroView filtros={{ ...FILTROS_VACIOS, ...cambios }} onLimpiar={onLimpiar} />
  );
  const { rerender } = render(vista(filtros), { wrapper: conProveedores() });
  return { onLimpiar, filtrar: (cambios: Partial<FiltrosTablero>) => rerender(vista(cambios)) };
}

/** Los cambios de fase enviados; las etiquetas de las filas se leen también con un POST. */
const movimientos = (api: ReturnType<typeof servir>) => escrituras(api).filter(([metodo]) => metodo === "PATCH");
const fase = (nombre: string) => screen.getByRole("region", { name: nombre });
const tarjetas = (nombre: string) =>
  within(fase(nombre))
    .getAllByRole("article")
    .map((tarjeta) => within(tarjeta).getByRole("link").textContent);

/** Arrastra una tarjeta a esa fase; devuelve si la zona la deja soltar. */
async function arrastrar(titulo: string, destino: string) {
  const dataTransfer = { setData: vi.fn(), effectAllowed: "" };
  fireEvent.dragStart((await screen.findByText(titulo)).closest("article")!, { dataTransfer });
  // `fireEvent` devuelve `false` cuando el manejador llama a `preventDefault`.
  const aceptada = !fireEvent.dragOver(fase(destino), { dataTransfer });
  fireEvent.drop(fase(destino), { dataTransfer });
  return aceptada;
}

beforeEach(() => {
  rol.activo = "member";
  conPantalla(1440);
});

describe("TableroView · qué se pide y de qué se habla", () => {
  it("pide los filtros al servidor en vez de filtrar la página en el navegador", async () => {
    const fetchMock = servir([fila(1, "Soporte SAP de nóminas")]);
    montar({ q: "nóminas", etiqueta: "4", responsable: "5", plazo: "7d", accion: "vencida" });

    expect(Object.fromEntries(await peticionDelListado(fetchMock))).toMatchObject({
      q: "nóminas",
      etiqueta: "4",
      responsible_user_id: "5",
      plazo: "7d",
      accion: "vencida",
      limit: String(TOPE_TABLERO),
      organization_id: "7",
    });
  });

  it("«sin responsable» se pide como tal, no como un usuario", async () => {
    const fetchMock = servir([fila(1, "Soporte SAP")]);
    montar({ responsable: SIN_RESPONSABLE });

    const params = await peticionDelListado(fetchMock);
    expect(params.get("sin_responsable")).toBe("true");
    expect(params.has("responsible_user_id")).toBe(false);
  });

  it("«sin importe» se pide al servidor y dice qué cuenta", async () => {
    const fetchMock = servir([fila(1, "Soporte SAP")]);
    montar({ importe: "sin_importe" });

    expect((await peticionDelListado(fetchMock)).get("sin_importe")).toBe("true");
    expect(await screen.findByText(/sin precio ofertado ni presupuesto sin IVA/)).toBeInTheDocument();
  });

  it("con filtros dice cuántas casan, que el río es de toda la organización y qué cuenta el plazo", async () => {
    servir([fila(1, "Soporte SAP de nóminas")]);
    montar({ plazo: "vencido" });

    expect(
      await screen.findByText(
        "1 oportunidad casa con los filtros. El río es de toda la organización. El plazo solo cuenta las abiertas sin presentar.",
      ),
    ).toBeInTheDocument();
  });

  it("la cuenta de la fase es la de la organización; con filtros, las que se ven y de cuántas", async () => {
    servir([fila(1, "Soporte SAP")]);
    const { filtrar } = montar();
    // Con su importe, que con filtros sería el de otro conjunto.
    expect(await screen.findByRole("button", { name: /^9 Identificada 4/ })).toBeInTheDocument();

    filtrar({ plazo: "7d" });
    expect(await screen.findByRole("button", { name: "1 Identificada de 9" })).toBeInTheDocument();
  });

  it("si el conjunto no cabe, lo dice en vez de presentar las que caben como todas", async () => {
    servir([fila(1, "Uno"), fila(2, "Dos")], 340);
    montar();

    expect(await screen.findByText(/Hay 340 oportunidades\./)).toBeInTheDocument();
    expect(screen.getByText(/Se ven las 2 con actividad más reciente/)).toBeInTheDocument();
  });

  it("sin filtros ni recorte no añade ningún aviso", async () => {
    servir([fila(1, "Uno")]);
    montar();

    await screen.findByText("Uno");
    expect(screen.queryByText(/casan? con los filtros|Hay \d+ oportunidades/)).not.toBeInTheDocument();
  });

  it("un filtro sin resultados ofrece quitarlo; borrarlo no anuncia un tablero vacío mientras llega", async () => {
    servir([]);
    const { onLimpiar, filtrar } = montar({ q: "zzz" });

    const vacio = (await screen.findByText("Ninguna oportunidad con estos filtros")).parentElement!;
    fireEvent.click(within(vacio).getByRole("button", { name: "Quitar filtros" }));
    expect(onLimpiar).toHaveBeenCalledTimes(1);
    filtrar({ q: "" });
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });

  it("sin ninguna oportunidad, solo el primer paso: ni cifras a cero ni río", async () => {
    servir([]);
    montar();

    await screen.findByText("Todavía no hay oportunidades");
    expect(screen.getByRole("link", { name: "Ir al Radar" })).toHaveAttribute("href", "/radar");
    expect(screen.getByRole("button", { name: "Importar histórico" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Fase" })).not.toBeInTheDocument();
  });

  it("si el listado falla se dice, y las cifras de la organización siguen", async () => {
    servirApi((url) => {
      if (url.startsWith("/api/v1/pursuits/metrics")) return METRICAS;
      if (url.startsWith("/api/v1/pursuits")) return respuesta(500, { detail: "caída" });
      return [];
    });
    montar({ plazo: "7d" });
    expect(await screen.findByText("No se pudieron cargar las oportunidades")).toBeInTheDocument();
    expect(screen.getByText("10 en juego.")).toBeInTheDocument();
    // Sin la lista no se sabe cuántas casan: ni «0 de 9» ni un «Decidir» que no lleva a ningún sitio.
    expect(screen.getByRole("button", { name: /^9 Identificada/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Decidir" })).not.toBeInTheDocument();
  });

  it("si fallan las cifras no se inventan: se dice, y las tarjetas siguen", async () => {
    servirApi((url) => {
      if (url.startsWith("/api/v1/pursuits/metrics")) return respuesta(500, { detail: "caída" });
      if (url.startsWith("/api/v1/pursuits")) return { items: [fila(1, "Uno")], total: 1, limit: 200, offset: 0 };
      return url.startsWith("/api/v1/etiquetas/por-objeto") ? { por_objeto: {} } : [];
    });
    montar();
    expect(await screen.findByText("No se pudieron cargar las cifras")).toBeInTheDocument();
    expect(screen.getByText("Uno")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Identificada" })).toBeInTheDocument();
  });
});

describe("TableroView · fases", () => {
  it("la frase dice cuántas hay y cuántas esperan tu decisión, y «Decidir» lleva a ellas", async () => {
    servir([fila(1, "Uno"), fila(2, "Por decidir", { status: "go_no_go" })]);
    montar();

    expect(await screen.findByText("10 en juego.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Decidir" }));
    expect(screen.getByRole("heading", { name: "Decisión" })).toBeInTheDocument();
    expect(screen.getByText("Por decidir")).toBeInTheDocument();
    expect(screen.queryByText("Uno")).not.toBeInTheDocument();

    // Al volver, el foco pasa al botón de su fase y no al principio de la página.
    fireEvent.click(screen.getByRole("button", { name: "Todas las fases" }));
    expect(screen.getByText("Uno")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: /^1 Decisión/ })).toHaveFocus());
  });

  it("cada fase va por plazo, lo que no tiene fecha al final, y no por el orden en que llega", async () => {
    servir([
      fila(1, "Sin fecha A", { tender_deadline: null }),
      fila(2, "Vence tarde", { tender_deadline: `${diaISOEnDias(60)}T10:00:00Z` }),
      fila(3, "Sin fecha B", { tender_deadline: null }),
      fila(4, "Vence antes"),
    ]);
    montar();

    await screen.findByText("Vence antes");
    expect(tarjetas("Identificada")).toEqual([
      "Órgano 4 Vence antes",
      "Órgano 2 Vence tarde",
      "Órgano 1 Sin fecha A",
      "Órgano 3 Sin fecha B",
    ]);
  });

  it("las cerradas son dos cuentas, y las tarjetas se ven al pedirlas", async () => {
    servir([fila(1, "Abierta"), fila(2, "Terminada", { status: "won", outcome: "won" })]);
    montar();

    await screen.findByText("Abierta");
    expect(fase("Cerradas")).toHaveTextContent("3perdidas");
    expect(fase("Cerradas")).toHaveTextContent("1retirada");
    expect(screen.queryByText("Terminada")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver cerradas" }));
    expect(within(fase("Cerradas")).getByText("Terminada")).toBeInTheDocument();
    // El botón pulsado desaparece: el foco sigue a lo que abre, y al volver regresa a él.
    await waitFor(() => expect(fase("Cerradas")).toHaveFocus());
    fireEvent.click(screen.getByRole("button", { name: "Todas las fases" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Ver cerradas" })).toHaveFocus());
  });

  it("si lo único que casa está cerrado, se abren las cerradas", async () => {
    servir([fila(1, "Perdida hace tiempo", { status: "lost", outcome: "lost" })]);
    montar({ q: "tiempo" });
    expect(await screen.findByText("Perdida hace tiempo")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Todas las fases" }));
    expect(screen.queryByText("Perdida hace tiempo")).not.toBeInTheDocument();
  });

  it("una fase vacía por los filtros, o por el recorte, no dice que no haya ninguna", async () => {
    servir([fila(1, "Uno")]);
    const { filtrar } = montar();
    await screen.findByText("Uno");
    const sinNada = fase("Decisión").textContent;

    filtrar({ plazo: "7d" });
    await waitFor(() => expect(fase("Decisión")).toHaveTextContent("Ninguna con estos filtros."));
    expect(fase("Decisión").textContent).not.toBe(sinNada);
  });

  it("«Decidir» quita los filtros si esconden las que esperan", async () => {
    servir([fila(1, "Uno")]);
    const { onLimpiar } = montar({ plazo: "7d" });
    fireEvent.click(await screen.findByRole("button", { name: "Decidir" }));
    expect(onLimpiar).toHaveBeenCalledTimes(1);
  });

  it("en una sola fase caben la próxima acción y lo que se espera de cada una", async () => {
    const expected_award = { metodo: "hito", fecha: "2027-03-04" } as Pursuit["expected_award"];
    servir([
      fila(1, "En marcha", { next_action: "Llamar al socio", next_action_due: diaISOEnDias(5) }),
      fila(2, "Presentada", { status: "submitted", expected_award }),
    ]);
    montar();
    fireEvent.click(await screen.findByRole("button", { name: /^9 Identificada/ }));
    expect(screen.getByText("Llamar al socio, en 5 días")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Presentada/ }));
    expect(screen.getByText("Adjudicación el 4 mar 2027")).toBeInTheDocument();
  });

  it("decidir desde la tarjeta pide el motivo y lleva la oportunidad a preparar la oferta", async () => {
    const items = [fila(1, "Por decidir", { status: "go_no_go" })];
    // Como la API: la siguiente lectura del listado ya la trae en su fase nueva.
    const api = servir(items, 1, () => (items[0] = { ...items[0], status: "preparing", decision: "go", version: 5 }));
    montar();

    fireEvent.click(await screen.findByRole("button", { name: "Go: Por decidir" }));
    // La decisión ya la dice el botón: la capa solo pregunta por qué.
    const guardar = await screen.findByRole("button", { name: "Guardar decisión" });
    expect(screen.getByRole("heading", { name: "Go" })).toBeInTheDocument();
    expect(guardar).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Motivo de la decisión"), { target: { value: "Encaja" } });
    fireEvent.click(guardar);

    await waitFor(() =>
      expect(movimientos(api)).toEqual([
        [
          "PATCH",
          "/api/v1/pursuits/1?organization_id=7",
          { status: "preparing", decision: "go", decision_reason: "Encaja", expected_version: 4 },
        ],
      ]),
    );
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("«Por decidir» pasa a Preparando oferta"));
    // «Go» ya no existe en su fase nueva: el foco sigue a la tarjeta.
    await waitFor(() => expect(screen.getByRole("link", { name: /Por decidir/ })).toHaveFocus());
  });

  it("si la decisión no se guarda, la capa sigue abierta con lo escrito", async () => {
    servir([fila(1, "Por decidir", { status: "go_no_go" })], 1, () => respuesta(500, { detail: "caída" }));
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Go: Por decidir" }));
    fireEvent.change(await screen.findByLabelText("Motivo de la decisión"), { target: { value: "Encaja" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar decisión" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByLabelText("Motivo de la decisión")).toHaveValue("Encaja");
    await waitFor(() => expect(screen.getByRole("button", { name: "Guardar decisión" })).toBeEnabled());
  });
});

describe("TableroView · mover", () => {
  it("el paso siguiente es un botón de la tarjeta y manda la versión que se veía", async () => {
    const abierta = fila(1, "Abierta");
    const api = servir([abierta], 1, () => ({ ...abierta, status: "qualifying", version: 5 }));
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Pasar a En cualificación: Abierta" }));

    await waitFor(() =>
      expect(movimientos(api)).toEqual([
        ["PATCH", "/api/v1/pursuits/1?organization_id=7", { status: "qualifying", expected_version: 4 }],
      ]),
    );
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("«Abierta» pasa a En cualificación"));
    await waitFor(() => expect(screen.getByRole("link", { name: /Abierta/ })).toHaveFocus());
  });

  it("al pulsar el botón, la tarjeta viaja a su columna", async () => {
    const animar = vi.fn();
    Element.prototype.animate = function (this: Element) {
      animar(this.id);
      return {} as Animation;
    };
    const abierta = fila(1, "Abierta");
    servir([abierta], 1, () => ({ ...abierta, status: "qualifying", version: 5 }));
    montar();
    const boton = await screen.findByRole("button", { name: "Pasar a En cualificación: Abierta" });
    await act(async () => void (await import("@/lib/movimiento")));
    fireEvent.pointerDown(boton);
    fireEvent.click(boton);
    await waitFor(() => expect(animar).toHaveBeenCalledWith("oportunidad-1"));
    Reflect.deleteProperty(Element.prototype, "animate");
  });

  it("soltarla en la fase siguiente hace lo mismo", async () => {
    const abierta = fila(1, "Abierta");
    const api = servir([abierta], 1, () => ({ ...abierta, status: "qualifying", version: 5 }));
    montar();
    expect(await arrastrar("Abierta", "En cualificación")).toBe(true);
    await waitFor(() => expect(movimientos(api)).toHaveLength(1));
  });

  it("al cerrarla, el aviso dice cómo acabó y no solo que está cerrada", async () => {
    servir([fila(1, "Abierta")], 1, () => fila(1, "Abierta", { status: "withdrawn", version: 5 }));
    montar();
    await arrastrar("Abierta", "Cerradas");
    const dialogo = within(await screen.findByRole("dialog"));
    fireEvent.click(dialogo.getAllByRole("button", { pressed: false })[0]);
    fireEvent.click(dialogo.getByRole("button", { name: "Retirar" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("«Abierta» pasa a Retirada"));
  });

  it("soltar una tarjeta en «Cerradas» pregunta el resultado, y al cerrarla el foco va a las cerradas", async () => {
    const items = [fila(1, "Abierta"), fila(2, "Otra")];
    servir(items, 2, () => (items[0] = { ...items[0], status: "withdrawn", version: 5 }));
    montar();
    await arrastrar("Abierta", "Cerradas");
    const dialogo = within(await screen.findByRole("dialog"));
    fireEvent.click(dialogo.getAllByRole("button", { pressed: false })[0]);
    fireEvent.click(dialogo.getByRole("button", { name: "Retirar" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Ver cerradas" })).toHaveFocus());
  });

  it.each([
    ["en escritorio", 1440, () => screen.getByRole("region", { name: "Identificada" })],
    ["en estrecho", 1024, () => screen.getByRole("button", { name: /^9 Identificada/ })],
  ])("%s, con una sola fase a la vista, el foco se queda en ella", async (_caso, ancho, destino) => {
    conPantalla(ancho);
    const items = [fila(1, "Abierta"), fila(2, "Otra")];
    servir(items, 2, () => (items[0] = { ...items[0], status: "qualifying", version: 5 }));
    montar();
    if (ancho === 1440) fireEvent.click(await screen.findByRole("button", { name: /^9 Identificada/ }));
    const avanzar = await screen.findByRole("button", { name: "Pasar a En cualificación: Abierta" });
    avanzar.focus();
    fireEvent.click(avanzar);
    await waitFor(() => expect(destino()).toHaveFocus());
    expect(screen.queryByText("Abierta")).not.toBeInTheDocument();
  });

  it("si otra persona la movió antes, la tarjeta vuelve a su fase y se dice por qué", async () => {
    let contestar: (respuesta: Response) => void = () => {};
    servir([fila(1, "Abierta")], 1, () => new Promise((resolve) => (contestar = resolve)));
    montar();
    await arrastrar("Abierta", "En cualificación");

    // Se pinta en su fase nueva sin esperar al servidor…
    expect(await within(fase("En cualificación")).findByText("Abierta")).toBeInTheDocument();

    // …y el 409 la devuelve.
    contestar(respuesta(409, { detail: "version conflict" }));
    expect(await within(fase("Identificada")).findByText("Abierta")).toBeInTheDocument();
    expect(within(fase("En cualificación")).queryByText("Abierta")).not.toBeInTheDocument();
    expect(toast.error).toHaveBeenCalledWith(
      "No se pudo mover la oportunidad",
      expect.objectContaining({ description: expect.stringContaining("Alguien del equipo la movió") }),
    );
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("una fase a la que el flujo no deja saltar no acepta la tarjeta", async () => {
    const api = servir([fila(1, "Abierta")]);
    montar();
    // Sin `preventDefault` en el `dragover` el navegador no llega a soltar.
    expect(await arrastrar("Abierta", "Presentada")).toBe(false);

    expect(within(fase("Identificada")).getByText("Abierta")).toBeInTheDocument();
    expect(movimientos(api)).toEqual([]);
  });

  it("el movimiento prohibido que llegue al hook se explica y no se envía", async () => {
    const api = servir([]);
    const { result } = renderHook(() => useTablero(), { wrapper: conProveedores() });

    // Con espera: la mutación llama a `fetch` después, y sin ella el recuento de abajo siempre da cero.
    await act(async () => result.current.moverA(fila(1, "Abierta"), "submitted"));

    expect(toast.warning).toHaveBeenCalledWith("«Abierta» no puede pasar a Presentada", {
      description: "Desde «Identificada» solo se avanza a «En cualificación» o se retira.",
    });
    expect(escrituras(api)).toEqual([]);
  });
});

it("con el rol de solo lectura el tablero se lee: ni se decide, ni se mueve, ni se arrastra", async () => {
  rol.activo = "viewer";
  const api = servir([
    fila(1, "Abierta"),
    fila(2, "Por decidir", { status: "go_no_go" }),
    fila(3, "En marcha", { status: "preparing", decision: "go" }),
  ]);
  montar();
  const tarjeta = (await screen.findByText("Abierta")).closest("article")!;
  expect(tarjeta).not.toHaveAttribute("draggable", "true");
  expect(screen.queryByRole("button", { name: /^(Decidir|Go|No-go|Pasar a|Presentar|Mover)/i })).toBeNull();
  await arrastrar("Abierta", "En cualificación");
  expect(movimientos(api)).toEqual([]);
});

describe("TableroView · en estrecho", () => {
  beforeEach(() => conPantalla(390));

  it("se abre una fase cada vez, y arranca en la decisión si hay alguna", async () => {
    servir([fila(1, "Primera"), fila(2, "Por decidir", { status: "go_no_go" })]);
    montar();

    expect(await screen.findByText("Por decidir")).toBeInTheDocument();
    expect(screen.queryByText("Primera")).not.toBeInTheDocument();

    const identificada = screen.getByRole("button", { name: /^9 Identificada/ });
    expect(identificada).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(identificada);
    expect(identificada).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Primera")).toBeInTheDocument();
    expect(screen.queryByText("Por decidir")).not.toBeInTheDocument();
  });

  it("sin decisiones pendientes, arranca en la primera fase que tiene algo", async () => {
    servir([fila(1, "En marcha", { status: "preparing" })]);
    montar();
    expect(await screen.findByText("En marcha")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Presentar: En marcha" })).toBeInTheDocument();
  });

  it("si lo único que casa está cerrado, se abren las cerradas", async () => {
    servir([fila(1, "Perdida hace tiempo", { status: "lost", outcome: "lost" })]);
    montar({ q: "tiempo" });
    expect(await screen.findByText("Perdida hace tiempo")).toBeInTheDocument();
    const cerradas = screen.getByRole("button", { name: "Cerradas 3 perdidas y 1 retirada" });
    expect(cerradas).toHaveAttribute("aria-expanded", "true");
  });
});

describe("TableroAcciones", () => {
  const cabecera = async (n: number | null, filtros: Partial<FiltrosTablero> = {}, miembros: object[] = []) => {
    const api = servirApi((url) => {
      if (url.includes("/members")) return miembros;
      if (!url.startsWith("/api/v1/pursuits/metrics")) return [];
      // Una API anterior no trae el reparto: no se sabe que no haya ninguna.
      return n === null ? {} : { oportunidades_por_estado: [{ estado: "identified", n }] };
    });
    const onCambiar = vi.fn();
    render(<TableroAcciones filtros={{ ...FILTROS_VACIOS, ...filtros }} onCambiar={onCambiar} />, {
      wrapper: conProveedores(),
    });
    await waitFor(() => expect(pedidas(api).some((p) => p.includes("/pursuits/metrics"))).toBe(true));
    await act(async () => {});
    return onCambiar;
  };

  it("no ofrece filtrar ni exportar hasta que hay algo que filtrar o exportar", async () => {
    await cabecera(0);
    await waitFor(() => expect(screen.queryByRole("button")).not.toBeInTheDocument());
  });

  it.each<[string, number | null, Partial<FiltrosTablero>, string]>([
    ["con alguna, aunque esté cerrada", 1, {}, "Filtros"],
    ["con un filtro puesto, que hay que poder quitar", 0, { plazo: "7d" }, "Filtros 1 activo"],
    ["sin saber cuántas hay", null, {}, "Filtros"],
  ])("%s, los controles están", async (_caso, n, filtros, nombre) => {
    await cabecera(n, filtros);
    expect(screen.getByRole("button", { name: "Exportar a CRM" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Importar histórico" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: nombre })).toBeInTheDocument();
  });

  it("los filtros se abren con su botón y escriben en los mismos filtros", async () => {
    const onCambiar = await cabecera(3);
    expect(screen.queryByRole("textbox", { name: "Buscar oportunidad" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Filtros" }));
    const buscador = await screen.findByRole("textbox", { name: "Buscar oportunidad" });
    // Es a donde lleva «/», también la primera vez, con los filtros aún por llegar.
    await waitFor(() => expect(buscador).toHaveFocus());
    fireEvent.change(buscador, { target: { value: "SAP" } });
    expect(onCambiar).toHaveBeenCalledWith({ q: "SAP" });
  });

  it("lo que cierra pronto está a un clic, y el mismo clic lo quita", async () => {
    const onCambiar = await cabecera(3, { plazo: "14d" });
    const pronto = screen.getByRole("button", { name: "Próximos 14 días" });
    expect(pronto).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(pronto);
    expect(onCambiar).toHaveBeenCalledWith({ plazo: "todos" });
  });
});

describe("DialogoCierreTablero", () => {
  const presentada = fila(9, "Gestión documental", { status: "submitted", submitted_at: "2026-05-04T10:00:00Z" });

  function abrir(detalle: () => unknown) {
    servirApi(detalle);
    render(<DialogoCierreTablero pursuit={presentada} onCancelar={vi.fn()} onConfirmar={vi.fn()} />, {
      wrapper: conProveedores(),
    });
    fireEvent.click(screen.getByRole("button", { name: "Ganada" }));
    fireEvent.change(screen.getByLabelText("Importe adjudicado (€)"), { target: { value: "1000" } });
  }
  const confirmar = () => screen.getByRole("button", { name: "Confirmar cierre" });

  it("la fila del listado no trae la adjudicación: la busca y propone su fecha", async () => {
    abrir(() => ({ ...presentada, adjudicacion: { fecha_adjudicacion: "2026-06-15" } }));
    // Hasta saberlo no se confirma con la fecha de hoy.
    expect(confirmar()).toBeDisabled();
    await waitFor(() => expect(screen.getByLabelText("Resuelta el")).toHaveValue("2026-06-15"));
    expect(confirmar()).toBeEnabled();
  });

  it("si no se puede leer, deja cerrar con la fecha a mano", async () => {
    abrir(() => Promise.reject(new Error("sin red")));
    await waitFor(() => expect(confirmar()).toBeEnabled());
  });
});
