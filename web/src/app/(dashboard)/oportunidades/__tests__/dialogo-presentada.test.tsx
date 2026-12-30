/**
 * Marcar presentada no tiene vuelta atrás: se pregunta desde el tablero, por
 * arrastre y por «Mover a». La API va doblada en `fetch` y los hooks son los de
 * verdad. El camino de la ficha está en `[id]/__tests__/path-y-salida.test.tsx`.
 */
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { toast } from "@/lib/toast";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import { crearQueryClientDePrueba } from "@/test/query-client";
import TableroView from "../_components/tablero-view";
import { FILTROS_VACIOS } from "../_lib/filtros-tablero";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
}));

const OFERTA = {
  id: 1,
  organization_id: 7,
  licitacion_id: "EXP-1",
  tender_title: "Soporte SAP",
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
  requisitos: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: false }],
};
const KIT = { items: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: false }] };

interface Servidor {
  control?: () => Promise<Response>;
  patch?: () => Promise<Response>;
  /** La que lleva la oportunidad en cada lectura del listado. */
  version?: () => number;
}

function montar({ control, patch, version = () => OFERTA.version }: Servidor = {}) {
  const fetchMock = vi.fn((...call: unknown[]) => {
    const url = callUrl(call);
    if (callMethod(call) === "PATCH") {
      return patch?.() ?? Promise.resolve(jsonResponse({ ...OFERTA, status: "submitted", version: 4 }));
    }
    if (url.includes("/kit/control")) return control?.() ?? Promise.resolve(jsonResponse(CONTROL));
    if (url.includes("/kit")) return Promise.resolve(jsonResponse(KIT));
    if (url.includes("/checklist")) {
      return Promise.resolve(jsonResponse({ requisitos_extraidos: 0, desconocido_extraidos: 0 }));
    }
    if (url.startsWith("/api/v1/pursuits/metrics")) return Promise.resolve(jsonResponse({ prevision_trimestral: {} }));
    if (url.startsWith("/api/v1/etiquetas/por-objeto")) return Promise.resolve(jsonResponse({ por_objeto: {} }));
    if (/^\/api\/v1\/pursuits(\?|$)/.test(url)) {
      const items = [{ ...OFERTA, version: version() }];
      return Promise.resolve(
        jsonResponse({ organization_id: 7, items, total: 1, limit: 200, offset: 0, has_more: false }),
      );
    }
    return Promise.resolve(jsonResponse([]));
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <TooltipProvider>
        <TableroView filtros={FILTROS_VACIOS} onCambiar={vi.fn()} onLimpiar={vi.fn()} />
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

// Entra por `next/dynamic`: su import en frío, fuera del plazo de cada test.
beforeAll(async () => {
  await import("../_components/dialogo-presentada");
}, 120_000);

afterEach(() => {
  cleanup();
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
    const patches = montar();
    const mover = await screen.findByRole("button", { name: "Mover «Soporte SAP» de fase" });
    const abrir = async () => {
      fireEvent.keyDown(mover, { key: "Enter" });
      const opcion = await screen.findByRole("menuitem", { name: "Presentada…" });
      opcion.focus();
      fireEvent.click(opcion);
      return within(await screen.findByRole("dialog", { name: "¿Marcar como presentada?" }));
    };
    // Al cancelar, el foco vuelve al botón del menú y no al principio de la página.
    fireEvent.click((await abrir()).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(mover).toHaveFocus());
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
    fireEvent.click(confirmar);

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(patches()).toEqual([{ status: "submitted", fecha_presentacion: ayer, expected_version: 3 }]);
    expect(toast.success).toHaveBeenCalledWith("«Soporte SAP» pasa a Presentada");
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
});
