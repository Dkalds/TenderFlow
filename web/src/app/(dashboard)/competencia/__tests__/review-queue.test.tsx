/**
 * Cola de revisión: la ventana de deshacer y la única alarma por fila.
 *
 * Lo que fijan estos tests es la decisión de diseño que hace posible el
 * «Deshacer» sin endpoint inverso: la escritura no sale hasta que se cierra la
 * ventana, así que deshacer no revierte nada — cancela.
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api-client";
import { ReviewQueue } from "../_components/review-queue";
import {
  nifEnConflicto,
  UNDO_MS,
  useReviewQueue,
  type EstadoRevision,
  type ReviewItem,
} from "../_hooks/use-review-queue";

const { apiMutate, fetchWithAuth } = vi.hoisted(() => ({
  apiMutate: vi.fn().mockResolvedValue({}),
  fetchWithAuth: vi.fn(),
}));

// Solo se doblan las llamadas: `ApiError` y los mensajes por estado son los
// reales, porque el error de la cola los enseña (`PanelError`).
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiMutate,
  fetchWithAuth,
}));

const ITEMS: ReviewItem[] = [
  {
    alias_normalizado: null,
    created_at: null,
    status: "pending",
    resolved_at: null,
    regla: null,
    id: 1,
    nombre_original: "INDRA SISTEMAS S.A",
    nif: "A28599033",
    score: 0.97,
    candidato_empresa_id: 10,
    candidato_nombre: "Indra Sistemas, S.A.",
    candidato_nif: "A28599033",
  },
  {
    alias_normalizado: null,
    created_at: null,
    status: "pending",
    resolved_at: null,
    regla: null,
    id: 3,
    nombre_original: "AYESA ADVANCED TECHNOLOGIES SA",
    nif: "B41002205",
    score: 0.91,
    candidato_empresa_id: 12,
    candidato_nombre: "Ayesa Advanced Technologies",
    candidato_nif: "A41002205",
  },
  {
    alias_normalizado: null,
    created_at: null,
    status: "pending",
    resolved_at: null,
    regla: null,
    id: 7,
    nombre_original: "BABEL SISTEMAS DE INFORMACION SL",
    nif: null,
    score: 0.79,
    candidato_empresa_id: 14,
    candidato_nombre: "Babel Sistemas de Información",
    candidato_nif: "A82292988",
  },
];

const UNA_PAGINA = { total: ITEMS.length, pagina: 0, onPaginaChange: () => {} };

function Wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // Los mismos proveedores que monta `components/providers.tsx` en la app.
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

/** Monta el hook dentro de un componente que pinta la cola de verdad. */
function ColaEnVivo() {
  const [estado, setEstado] = React.useState<EstadoRevision>("pendientes");
  const cola = useReviewQueue({ enabled: true, estado });
  return (
    <ReviewQueue
      items={cola.items}
      total={cola.total}
      pagina={cola.pagina}
      onPaginaChange={cola.setPagina}
      loading={cola.isLoading}
      error={cola.isError}
      onRetry={() => {}}
      estado={estado}
      onEstadoChange={setEstado}
      filtro="all"
      onFiltroChange={() => {}}
      onDecidir={(ids, accept) => cola.decidir(ids, accept)}
    />
  );
}

/** El hook con «Deshacer» a mano: en la app lo ofrece el toast, no la cola. */
function ColaConDeshacer({ onCommitError }: { onCommitError?: () => void }) {
  const cola = useReviewQueue({ enabled: true, onCommitError });
  return (
    <>
      {cola.items.map((item) => (
        <p key={item.id}>{item.nombre_original}</p>
      ))}
      <button onClick={() => cola.decidir([1], true)}>Unir la primera</button>
      <button onClick={cola.deshacer}>Deshacer</button>
    </>
  );
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  apiMutate.mockClear();
  fetchWithAuth.mockResolvedValue({ items: ITEMS, total: ITEMS.length });
});

afterEach(() => {
  vi.useRealTimers();
  cleanup();
});

describe("nifEnConflicto", () => {
  it("marca sólo la fila cuyos dos NIF se contradicen", () => {
    // Es la única alarma de la fila: la similitud pasó a barra neutra porque
    // tener semáforo de score *y* NIF en rojo era juzgar lo mismo dos veces.
    expect(nifEnConflicto(ITEMS[0])).toBe(false);
    expect(nifEnConflicto(ITEMS[1])).toBe(true);
  });

  it("no llama conflicto a un NIF que la fuente no trae", () => {
    // Sin NIF en origen no hay contradicción, hay ausencia.
    expect(nifEnConflicto(ITEMS[2])).toBe(false);
  });
});

describe("ventana de deshacer", () => {
  const PRIMERA = "INDRA SISTEMAS S.A";

  async function decidirLaPrimera(onCommitError?: () => void) {
    const { unmount } = render(<ColaConDeshacer onCommitError={onCommitError} />, { wrapper: Wrapper });
    await screen.findByText(PRIMERA);
    fireEvent.click(screen.getByRole("button", { name: "Unir la primera" }));
    expect(screen.queryByText(PRIMERA)).toBeNull();
    expect(apiMutate).not.toHaveBeenCalled();
    return unmount;
  }

  it("deshacer dentro del plazo devuelve la fila y no escribe nada, tampoco al vencer", async () => {
    await decidirLaPrimera();

    fireEvent.click(screen.getByRole("button", { name: "Deshacer" }));
    expect(screen.getByText(PRIMERA)).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(UNDO_MS + 10));
    expect(apiMutate).not.toHaveBeenCalled();
  });

  it("salir de la pantalla dentro del plazo manda la decisión, no la pierde", async () => {
    const unmount = await decidirLaPrimera();

    unmount();

    expect(apiMutate.mock.calls).toEqual([["POST", "/api/v1/empresas/reviews/1", { accept: true }]]);
  });

  it("si la escritura falla, la fila vuelve y se avisa una vez", async () => {
    const onCommitError = vi.fn();
    await decidirLaPrimera(onCommitError);
    apiMutate.mockRejectedValueOnce(new ApiError(500, "caída"));

    await act(() => vi.advanceTimersByTimeAsync(UNDO_MS + 10));

    expect(apiMutate).toHaveBeenCalledTimes(1);
    expect(onCommitError).toHaveBeenCalledTimes(1);
    expect(screen.getByText(PRIMERA)).toBeInTheDocument();
  });
});

describe("cola de revisión", () => {
  it("pinta «Unir» y «Nueva» con texto, no con iconos sueltos", async () => {
    // En una cola donde cada clic reescribe el maestro, saber qué hace el
    // botón no puede depender de dejar el ratón quieto encima.
    render(<ColaEnVivo />, { wrapper: Wrapper });
    await screen.findAllByRole("button", { name: "Unir" });
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(3);
    expect(screen.getAllByRole("button", { name: "Nueva" })).toHaveLength(3);
  });

  it("saca la fila al decidir, pero no escribe hasta cerrar la ventana", async () => {
    render(<ColaEnVivo />, { wrapper: Wrapper });
    const unir = await screen.findAllByRole("button", { name: "Unir" });

    fireEvent.click(unir[0]);

    // La cola responde al instante…
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(2));
    // …y la escritura todavía no ha salido: eso es lo que hace real el
    // «Deshacer» del toast, que no tiene endpoint inverso al que llamar.
    expect(apiMutate).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(UNDO_MS + 10);
    expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/empresas/reviews/1", {
      accept: true,
    });
  });

  it("«Unir los ≥ 90 %» pide confirmación antes de tocar el lote", async () => {
    render(<ColaEnVivo />, { wrapper: Wrapper });
    const boton = await screen.findByRole("button", { name: /Unir los ≥ 90 %/ });
    // Dos de los tres matches pasan del umbral.
    expect(boton).toHaveTextContent("(2)");

    fireEvent.click(boton);
    expect(apiMutate).not.toHaveBeenCalled();
    expect(screen.getByText(/Se recalculan importe resuelto y cuotas/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Unir todos" }));
    await vi.advanceTimersByTimeAsync(UNDO_MS + 10);
    expect(apiMutate).toHaveBeenCalledTimes(2);
  });

  it("cancelar el lote no decide nada", async () => {
    render(<ColaEnVivo />, { wrapper: Wrapper });
    fireEvent.click(await screen.findByRole("button", { name: /Unir los ≥ 90 %/ }));
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));

    await vi.advanceTimersByTimeAsync(UNDO_MS + 10);
    expect(apiMutate).not.toHaveBeenCalled();
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(3);
  });

  it("el filtro de confianza recorta la lista sin decidir por nadie", async () => {
    const { rerender } = render(
      <ReviewQueue
        items={ITEMS}
        {...UNA_PAGINA}
        loading={false}
        error={false}
        onRetry={() => {}}
        filtro="all"
        onFiltroChange={() => {}}
        estado="pendientes"
        onEstadoChange={() => {}}
        onDecidir={() => {}}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(3);

    rerender(
      <ReviewQueue
        items={ITEMS}
        {...UNA_PAGINA}
        loading={false}
        error={false}
        onRetry={() => {}}
        filtro="doubt"
        onFiltroChange={() => {}}
        estado="pendientes"
        onEstadoChange={() => {}}
        onDecidir={() => {}}
      />,
    );
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(1);
    expect(screen.getByText(/1 de 3 coincidencias dudosas/)).toBeInTheDocument();
  });

  it("un filtro sin resultados distingue «cola vacía» de «nada en este filtro»", () => {
    render(
      <ReviewQueue
        items={ITEMS}
        {...UNA_PAGINA}
        loading={false}
        error={false}
        onRetry={() => {}}
        filtro="safe"
        onFiltroChange={() => {}}
        estado="pendientes"
        onEstadoChange={() => {}}
        onDecidir={() => {}}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.queryByText("Cola vacía")).not.toBeInTheDocument();

    cleanup();
    render(
      <ReviewQueue
        items={[]}
        {...UNA_PAGINA}
        total={0}
        loading={false}
        error={false}
        onRetry={() => {}}
        filtro="all"
        onFiltroChange={() => {}}
        estado="pendientes"
        onEstadoChange={() => {}}
        onDecidir={() => {}}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getByText("Cola vacía")).toBeInTheDocument();
  });

  it("lo que decidió una regla se consulta con su motivo y se cambia por lo contrario", async () => {
    const automaticas: ReviewItem[] = [
      { ...ITEMS[0], status: "accepted", regla: "nif_compatible" },
      { ...ITEMS[1], status: "rejected", regla: "nif_distinto" },
      { ...ITEMS[2], status: "rejected", regla: "mezcla_sin_separar" },
    ];
    fetchWithAuth.mockImplementation((url: string) =>
      Promise.resolve(url.includes("estado=automaticas") ? { items: automaticas, total: 3 } : { items: [], total: 0 }),
    );
    render(<ColaEnVivo />, { wrapper: Wrapper });
    await screen.findByText("Cola vacía");
    fireEvent.click(screen.getByRole("button", { name: "Automáticas" }));

    expect(await screen.findByText("El NIF coincide en lo visible")).toBeInTheDocument();
    expect(screen.getByText("Los dos NIF son distintos")).toBeInTheDocument();
    expect(screen.getByText("La otra ficha mezcla empresas")).toBeInTheDocument();
    // Ya está decidido: ni similitud que filtrar ni lote que unir.
    expect(screen.queryByRole("button", { name: /90 %/ })).not.toBeInTheDocument();
    // Un botón por fila, el contrario de lo que se hizo.
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Separar" }));
    await vi.advanceTimersByTimeAsync(UNDO_MS + 10);
    expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/empresas/reviews/1", { accept: false });
  });

  it("todas las decisiones automáticas se alcanzan: total real, páginas y solo lo que se unió", async () => {
    const pedidas: string[] = [];
    const fila = (id: number): ReviewItem => ({
      ...ITEMS[0],
      id,
      nombre_original: `Empresa ${id}`,
      status: "accepted",
      regla: "sin_nif",
    });
    let total = 201;
    fetchWithAuth.mockImplementation((url: string) => {
      pedidas.push(url);
      const pedido = new URL(url, "http://localhost").searchParams;
      if (pedido.get("estado") === "pendientes") return Promise.resolve({ items: [], total: 0 });
      const desde = Number(pedido.get("offset"));
      const cuantas = Math.max(0, Math.min(100, total - desde));
      return Promise.resolve({ items: Array.from({ length: cuantas }, (_, i) => fila(desde + i + 1)), total });
    });
    render(<ColaEnVivo />, { wrapper: Wrapper });
    await screen.findByText("Cola vacía");
    fireEvent.click(screen.getByRole("button", { name: "Automáticas" }));
    expect(await screen.findByText("201 decisiones sin revisar")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "3" }));
    expect(await screen.findByText("Empresa 201")).toBeInTheDocument();

    // Al deshacer la única de la última página, se vuelve a la que queda.
    total = 200;
    fireEvent.click(screen.getByRole("button", { name: "Separar" }));
    await vi.advanceTimersByTimeAsync(UNDO_MS + 10);
    expect(await screen.findByText("Empresa 101")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Unidas" }));
    await waitFor(() => expect(pedidas.at(-1)).toContain("offset=0&estado=unidas"));
  });

  it("el error de la cola es del bloque y ofrece reintentar", () => {
    const onRetry = vi.fn();
    render(
      <ReviewQueue
        items={[]}
        {...UNA_PAGINA}
        total={0}
        loading={false}
        error={new ApiError(500, "Internal Server Error", undefined, "GET /api/v1/empresas/reviews")}
        onRetry={onRetry}
        filtro="all"
        onFiltroChange={() => {}}
        estado="pendientes"
        onEstadoChange={() => {}}
        onDecidir={() => {}}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo cargar la cola de revisión");
    // La ruta va plegada en el «Detalle técnico», no a la vista.
    expect(screen.getByText(/500 · GET \/api\/v1\/empresas\/reviews/).closest("details")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    expect(onRetry).toHaveBeenCalled();
  });
});
