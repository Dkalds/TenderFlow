/**
 * Marcar presentada no tiene vuelta atrás: se pregunta desde el tablero, por
 * arrastre y por «Mover a». La API va doblada en `fetch` y los hooks son los de
 * verdad. El camino de la ficha está en `[id]/__tests__/resumen.test.tsx`.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { onlineManager, QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { pursuitKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import { conPantalla } from "@/test/pantalla";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { callMethod, callUrl, respuesta } from "@/test/respuesta-api";
import TableroView from "../_components/tablero-view";
import { FILTROS_VACIOS } from "../_lib/filtros-tablero";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
}));

const jsonResponse = (cuerpo: unknown, status = 200) => respuesta(status, cuerpo);

const OFERTA = {
  id: 1,
  organization_id: 7,
  licitacion_id: "EXP-1",
  tender_title: "Soporte SAP",
  tender_organo: "Ayuntamiento",
  tender_deadline: null,
  responsible_user_id: 5,
  next_action: "Cerrar el sobre",
  status: "preparing",
  decision: "go",
  decision_reason: "Encaja",
  offer_price_eur: null,
  outcome: "pending",
  adjudicacion: null,
  version: 3,
};
const CONTROL = {
  bloqueos: [
    "El plazo de presentación ha vencido.",
    "Falta el precio de la oferta.",
    "SOBRE A · DEUC: pendiente (sin asignar).",
  ],
  avisos: [],
  adjuntos: [],
  requisitos: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: false }],
};
const KIT = { items: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: false }] };

interface Servidor {
  control?: () => Promise<Response>;
  patch?: () => Promise<Response>;
  /** La que lleva la oportunidad en cada lectura. */
  version?: () => number;
  /** Lo que otra persona haya cambiado cuando se lee el detalle. */
  detalle?: () => object;
  /** Si el listado, con sus filtros, sigue trayendo la oportunidad. */
  enLista?: () => boolean;
  /** La fase con la que la trae el listado. */
  estado?: () => string;
  kit?: object;
  /** Si las lecturas se quedan sin respuesta. */
  colgada?: () => boolean;
  /** Lo que ya había en caché al abrir, de haber pasado por la ficha. */
  sembrar?: (cliente: QueryClient) => void;
}

function montar({
  control,
  patch,
  version = () => OFERTA.version,
  detalle = () => ({}),
  enLista = () => true,
  estado = () => OFERTA.status,
  kit = KIT,
  colgada = () => false,
  sembrar,
}: Servidor = {}) {
  const fetchMock = vi.fn((...call: unknown[]) => {
    const url = callUrl(call);
    if (callMethod(call) === "PATCH") {
      return patch?.() ?? Promise.resolve(jsonResponse({ ...OFERTA, status: "submitted", version: 4 }));
    }
    if (colgada()) return new Promise<Response>(() => {});
    if (url.includes("/kit/control")) return control?.() ?? Promise.resolve(jsonResponse(CONTROL));
    if (url.includes("/kit")) return Promise.resolve(jsonResponse(kit));
    if (url.includes("/checklist")) {
      return Promise.resolve(jsonResponse({ requisitos_extraidos: 0, desconocido_extraidos: 0 }));
    }
    if (url.startsWith("/api/v1/pursuits/metrics")) return Promise.resolve(jsonResponse({ prevision_trimestral: {} }));
    if (url.startsWith("/api/v1/etiquetas/por-objeto")) return Promise.resolve(jsonResponse({ por_objeto: {} }));
    if (/^\/api\/v1\/pursuits(\?|$)/.test(url)) {
      const items = enLista() ? [{ ...OFERTA, version: version(), status: estado() }] : [];
      return Promise.resolve(
        jsonResponse({ organization_id: 7, items, total: items.length, limit: 200, offset: 0, has_more: false }),
      );
    }
    if (/^\/api\/v1\/pursuits\/1(\?|$)/.test(url)) {
      return Promise.resolve(jsonResponse({ ...OFERTA, version: version(), ...detalle() }));
    }
    return Promise.resolve(jsonResponse([]));
  });
  vi.stubGlobal("fetch", fetchMock);
  const cliente = crearQueryClientDePrueba();
  sembrar?.(cliente);
  render(
    <QueryClientProvider client={cliente}>
      <TooltipProvider>
        <TableroView filtros={FILTROS_VACIOS} onLimpiar={vi.fn()} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return () =>
    fetchMock.mock.calls
      .filter((call) => callMethod(call) === "PATCH")
      .map((call) => JSON.parse((call[1] as RequestInit).body as string) as unknown);
}

async function arrastrarAPresentada() {
  const dataTransfer = { setData: vi.fn(), effectAllowed: "" };
  fireEvent.dragStart((await screen.findByText("Soporte SAP")).closest("article")!, { dataTransfer });
  const zona = screen.getByRole("region", { name: "Presentada" }).lastElementChild!;
  fireEvent.dragOver(zona, { dataTransfer });
  fireEvent.drop(zona, { dataTransfer });
  return within(await screen.findByRole("dialog", { name: "¿Marcar como presentada?" }));
}

const enFase = (nombre: string) => within(screen.getByRole("region", { name: nombre, hidden: true }));

// Llegan después de pintar: su import en frío, fuera del plazo de cada test.
beforeAll(async () => {
  await import("../_components/dialogo-presentada");
  await import("../_components/mover-menu-opciones");
}, 120_000);

beforeEach(() => conPantalla(1440));

afterEach(() => {
  cleanup();
  onlineManager.setOnline(true);
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("DialogoPresentada en el tablero", () => {
  it("soltar en Presentada pregunta, y dice lo que falta sin repetirlo", async () => {
    const patches = montar();
    const dialogo = await arrastrarAPresentada();

    expect(await dialogo.findByText("Documentación del kit lista · 0 de 1 listos")).toBeInTheDocument();
    expect(dialogo.getByText("Oferta prevista con el precio final")).toBeInTheDocument();
    expect(dialogo.getByText("El plazo de presentación ha vencido.")).toBeInTheDocument();
    // El precio y el documento del kit ya son un paso.
    expect(dialogo.queryByText("Falta el precio de la oferta.")).not.toBeInTheDocument();
    expect(dialogo.queryByText(/DEUC/)).not.toBeInTheDocument();
    expect(patches()).toHaveLength(0);
  });

  it("Escape no cambia nada: ni petición ni tarjeta movida", async () => {
    const patches = montar();
    await arrastrarAPresentada();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(enFase("Preparando oferta").getByText("Soporte SAP")).toBeInTheDocument();
    expect(patches()).toHaveLength(0);
  });

  it("«Mover a» abre el mismo diálogo, y la fecha viaja con el cambio de fase", async () => {
    let fase = "preparing";
    const patches = montar({ estado: () => fase });
    // Se busca cada vez: el provisional deja su sitio al real cuando llega el menú.
    const mover = () => screen.findByRole("button", { name: "Mover «Soporte SAP» de fase" });
    const abrir = async () => {
      fireEvent.keyDown(await mover(), { key: "Enter" });
      const opcion = await screen.findByRole("menuitem", { name: "Presentada…" });
      opcion.focus();
      fireEvent.click(opcion);
      return within(await screen.findByRole("dialog", { name: "¿Marcar como presentada?" }));
    };
    // Al cancelar, el foco vuelve al botón del menú y no al principio de la página.
    fireEvent.click((await abrir()).getByRole("button", { name: "Cancelar" }));
    const boton = await mover();
    await waitFor(() => expect(boton).toHaveFocus());
    const dialogo = await abrir();

    const fecha = dialogo.getByLabelText("Presentada el");
    expect(fecha).toHaveValue(diaISO());
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());

    // Lo que la API rechazaría no se puede mandar.
    fireEvent.change(fecha, { target: { value: diaISOEnDias(1) } });
    expect(dialogo.getByText("La fecha no puede ser futura.")).toBeInTheDocument();
    expect(confirmar).toBeDisabled();
    fireEvent.change(fecha, { target: { value: "" } });
    expect(confirmar).toBeDisabled();

    const ayer = diaISOEnDias(-1);
    fireEvent.change(fecha, { target: { value: ayer } });
    fase = "submitted";
    fireEvent.click(confirmar);

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(patches()).toEqual([{ status: "submitted", fecha_presentacion: ayer, expected_version: 3 }]);
    expect(toast.success).toHaveBeenCalledWith("«Soporte SAP» pasa a Presentada");
    // Presentada, la tarjeta es otra y su botón del menú también: el foco la sigue.
    await waitFor(() => expect(screen.getByRole("link", { name: /Soporte SAP/ })).toHaveFocus());
  });

  it("el precio que falta se anota ahí mismo y va en el mismo cambio", async () => {
    const patches = montar();
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    const precio = dialogo.getByLabelText("Precio ofertado, sin IVA (€)");

    fireEvent.change(precio, { target: { value: "-5" } });
    expect(precio).toBeInvalid();
    expect(confirmar).toBeDisabled();
    expect(dialogo.getByText("Oferta prevista con el precio final")).toBeInTheDocument();

    fireEvent.change(precio, { target: { value: "170.000" } });
    // Escrito, ya no falta; y el control, que aún no lo sabe, no lo contradice.
    expect(dialogo.queryByText("Oferta prevista con el precio final")).not.toBeInTheDocument();
    expect(dialogo.queryByText("Falta el precio de la oferta.")).not.toBeInTheDocument();
    fireEvent.click(confirmar);

    await waitFor(() => expect(patches()).toHaveLength(1));
    expect(patches()).toEqual([
      { status: "submitted", fecha_presentacion: diaISO(), offer_price_eur: 170_000, expected_version: 3 },
    ]);
  });

  it("con el precio puesto no lo vuelve a pedir", async () => {
    montar({ detalle: () => ({ offer_price_eur: 170_000, version: 4 }) });
    const dialogo = await arrastrarAPresentada();
    await waitFor(() => expect(dialogo.getByRole("button", { name: "Marcar presentada" })).toBeEnabled());
    expect(dialogo.queryByLabelText(/Precio ofertado/)).not.toBeInTheDocument();
  });

  it("mientras comprueba no dice que no falte nada ni deja confirmar", async () => {
    let responder: (respuesta: Response) => void = () => {};
    montar({ control: () => new Promise((resolve) => (responder = resolve)) });
    const dialogo = await arrastrarAPresentada();

    expect(dialogo.getByText("Comprobando qué falta…")).toBeInTheDocument();
    expect(dialogo.queryByText(/No queda ningún paso/)).not.toBeInTheDocument();
    expect(dialogo.getByRole("button", { name: "Marcar presentada" })).toBeDisabled();

    await waitFor(() => expect(dialogo.getByText("Comprobando qué falta…")).toBeInTheDocument());
    await act(async () => responder(jsonResponse(CONTROL)));
    expect(await dialogo.findByText("El plazo de presentación ha vencido.")).toBeInTheDocument();
  });

  it("si el control no se puede leer, lo dice y deja seguir", async () => {
    montar({ control: () => Promise.resolve(jsonResponse({ detail: "no" }, 404)) });
    const dialogo = await arrastrarAPresentada();
    expect(await dialogo.findByText("No se pudo comprobar todo: puede faltar algo más.")).toBeInTheDocument();
    expect(dialogo.getByRole("button", { name: "Marcar presentada" })).toBeEnabled();
  });

  it("no da por buena una copia vieja del control que no se pudo volver a leer", async () => {
    montar({
      control: () => Promise.resolve(jsonResponse({ detail: "no" }, 404)),
      sembrar: (cliente) =>
        cliente.setQueryData(pursuitKeys.controlOferta(1, 7), { ...CONTROL, bloqueos: [], requisitos: [] }),
    });
    const dialogo = await arrastrarAPresentada();
    expect(await dialogo.findByText("No se pudo comprobar todo: puede faltar algo más.")).toBeInTheDocument();
  });

  const KIT_LISTO = { items: [{ ...KIT.items[0], listo: true }] };

  it("vuelve a leer el kit aunque la copia de la ficha sea reciente", async () => {
    montar({ sembrar: (cliente) => cliente.setQueryData(pursuitKeys.kit(1, 7), KIT_LISTO) });
    const dialogo = await arrastrarAPresentada();
    expect(await dialogo.findByText("Documentación del kit lista · 0 de 1 listos")).toBeInTheDocument();
  });

  it("sin conexión, no da por buena la copia que ya tenía", async () => {
    montar({
      sembrar: (cliente) => {
        cliente.setQueryData(pursuitKeys.kit(1, 7), KIT_LISTO);
        cliente.setQueryData([...pursuitKeys.checklist(1), 7], { requisitos_extraidos: 0, desconocido_extraidos: 0 });
        cliente.setQueryData(pursuitKeys.controlOferta(1, 7), { ...CONTROL, bloqueos: [], requisitos: [] });
      },
    });
    await screen.findByText("Soporte SAP");
    onlineManager.setOnline(false);
    const dialogo = await arrastrarAPresentada();
    expect(await dialogo.findByText("No se pudo comprobar todo: puede faltar algo más.")).toBeInTheDocument();
  });

  it("se cierra al aceptarse, sin esperar a que acaben las relecturas", async () => {
    let enviada = false;
    montar({
      patch: () => {
        enviada = true;
        return Promise.resolve(jsonResponse({ ...OFERTA, status: "submitted", version: 4 }));
      },
      colgada: () => enviada,
    });
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(toast.success).toHaveBeenCalledWith("«Soporte SAP» pasa a Presentada");
    // La lista aún es la vieja: la tarjeta va donde dice el aviso.
    expect(enFase("Presentada").getByText("Soporte SAP")).toBeInTheDocument();
  });

  it("releída la lista, la tarjeta va donde esta diga", async () => {
    let enviada = false;
    montar({
      patch: () => {
        enviada = true;
        return Promise.resolve(jsonResponse({ ...OFERTA, status: "submitted", version: 4 }));
      },
      // Alguien la devolvió a otra fase justo después: manda el servidor.
      estado: () => (enviada ? "qualifying" : OFERTA.status),
    });
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);
    await waitFor(() => expect(enFase("En cualificación").getByText("Soporte SAP")).toBeInTheDocument());
  });

  it("tras un conflicto vuelve a leer también el kit", async () => {
    const kit = { items: [{ ...KIT.items[0] }] };
    montar({
      kit,
      patch: () => {
        kit.items[0].listo = true;
        return Promise.resolve(jsonResponse({ detail: "version conflict" }, 409));
      },
    });
    const dialogo = await arrastrarAPresentada();
    expect(await dialogo.findByText(/· 0 de 1 listos/)).toBeInTheDocument();
    fireEvent.click(dialogo.getByRole("button", { name: "Marcar presentada" }));
    await dialogo.findByRole("alert");
    await waitFor(() => expect(dialogo.getByRole("button", { name: "Marcar presentada" })).toBeEnabled());
    expect(dialogo.queryByText(/· 0 de 1 listos/)).not.toBeInTheDocument();
  });

  it("un documento pendiente en el control se dice aunque el kit lo dé por listo", async () => {
    montar({ kit: KIT_LISTO });
    const dialogo = await arrastrarAPresentada();
    expect(await dialogo.findByText(/SOBRE A · DEUC: pendiente/)).toBeInTheDocument();
  });

  it("mientras se envía no se puede cerrar, y el fallo se ve en el diálogo sin toast", async () => {
    let responder: (respuesta: Response) => void = () => {};
    montar({ patch: () => new Promise((resolve) => (responder = resolve)) });
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);

    const enviando = await dialogo.findByRole("button", { name: "Marcando…" });
    expect(enviando).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(enviando);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    await waitFor(() => expect(confirmar).toHaveTextContent("Marcando…"));
    await act(async () => responder(jsonResponse({ detail: "version conflict" }, 409)));
    expect(await dialogo.findByRole("alert")).toHaveTextContent(/Alguien del equipo la cambió/);
    expect(enFase("Preparando oferta").getByText("Soporte SAP")).toBeInTheDocument();
    await waitFor(() => expect(confirmar).toBeEnabled());
    expect(toast.error).not.toHaveBeenCalled();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("tras un conflicto, reintentar manda la versión nueva y no pierde la fecha", async () => {
    let version = 3;
    const enviadas = montar({
      version: () => version,
      patch: () => {
        if (version === 4) return Promise.resolve(jsonResponse({ ...OFERTA, status: "submitted", version: 5 }));
        version = 4; // Otra persona guardó entretanto.
        return Promise.resolve(jsonResponse({ detail: "version conflict" }, 409));
      },
    });
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    const ayer = diaISOEnDias(-1);
    fireEvent.change(dialogo.getByLabelText("Presentada el"), { target: { value: ayer } });
    fireEvent.click(confirmar);
    await dialogo.findByRole("alert");
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);
    await waitFor(() => expect(enviadas()).toHaveLength(2));
    expect(enviadas()).toEqual([
      { status: "submitted", fecha_presentacion: ayer, expected_version: 3 },
      { status: "submitted", fecha_presentacion: ayer, expected_version: 4 },
    ]);
  });

  it("aunque salga del listado filtrado, el reintento lleva la versión nueva", async () => {
    let version = 3;
    const enviadas = montar({
      version: () => version,
      enLista: () => version === 3,
      patch: () => {
        if (version === 4) return Promise.resolve(jsonResponse({ ...OFERTA, status: "submitted", version: 5 }));
        version = 4;
        return Promise.resolve(jsonResponse({ detail: "version conflict" }, 409));
      },
    });
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);
    await dialogo.findByRole("alert");
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);
    await waitFor(() => expect(enviadas()).toHaveLength(2));
    expect(enviadas()[1]).toMatchObject({ expected_version: 4 });
  });

  it("si ya la presentó otra persona, lo dice y no deja mandarla otra vez", async () => {
    let movida = false;
    const enviadas = montar({
      detalle: () => (movida ? { status: "submitted", version: 4 } : {}),
      patch: () => {
        movida = true;
        return Promise.resolve(jsonResponse({ detail: "version conflict" }, 409));
      },
    });
    const dialogo = await arrastrarAPresentada();
    const confirmar = dialogo.getByRole("button", { name: "Marcar presentada" });
    await waitFor(() => expect(confirmar).toBeEnabled());
    fireEvent.click(confirmar);

    expect(await dialogo.findByText(/ya la ha movido: está en «Presentada»/)).toBeInTheDocument();
    expect(dialogo.queryByRole("button", { name: "Marcar presentada" })).not.toBeInTheDocument();
    expect(dialogo.queryByText("Sin completar")).not.toBeInTheDocument();
    // El aspa de la esquina se llama igual.
    fireEvent.click(dialogo.getAllByRole("button", { name: "Cerrar" })[0]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(enviadas()).toHaveLength(1);
  });
});
