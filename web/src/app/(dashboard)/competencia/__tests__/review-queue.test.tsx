/**
 * Cola de revisión: la ventana de deshacer y la única alarma por fila. La
 * escritura no sale hasta que se cierra la ventana, así que deshacer no revierte
 * nada (no hay endpoint inverso): cancela.
 */
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ApiError } from "@/lib/api-client";
import { conProveedores } from "@/test/proveedores";
import { ReviewQueue } from "../_components/review-queue";
import {
  nifEnConflicto,
  UNDO_MS,
  useReviewQueue,
  type EstadoRevision,
  type ReviewItem,
} from "../_hooks/use-review-queue";

const { apiMutate, fetchWithAuth } = vi.hoisted(() => ({
  apiMutate: vi.fn().mockResolvedValue({ resueltas: [], omitidas: [] }),
  fetchWithAuth: vi.fn(),
}));

const RUTA = "/api/v1/empresas/reviews";

// `ApiError` y los mensajes por estado son los reales: el error de la cola los enseña.
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiMutate,
  fetchWithAuth,
}));

const INDRA: ReviewItem = {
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
};
const AYESA = { ...INDRA, id: 3, nombre_original: "AYESA", nif: "B41002205", score: 0.91, candidato_nif: "A41002205" };
const BABEL = { ...INDRA, id: 7, nombre_original: "BABEL SL", nif: null, score: 0.79, candidato_nif: "A82292988" };
const ITEMS = [INDRA, AYESA, BABEL];

/** La cola con `items` fijos, sin el hook. */
function cola(props: Partial<React.ComponentProps<typeof ReviewQueue>> = {}) {
  const items = props.items ?? ITEMS;
  return (
    <ReviewQueue
      items={items}
      total={items.length}
      pagina={0}
      onPaginaChange={() => {}}
      loading={false}
      error={false}
      onRetry={() => {}}
      filtro="all"
      onFiltroChange={() => {}}
      estado="pendientes"
      onEstadoChange={() => {}}
      onDecidir={() => {}}
      {...props}
    />
  );
}

/** El hook de verdad pintado en la cola de verdad. */
function ColaEnVivo() {
  const [estado, setEstado] = React.useState<EstadoRevision>("pendientes");
  const { items, total, pagina, setPagina, isLoading, isError, decidir } = useReviewQueue({ enabled: true, estado });
  return cola({
    items,
    total,
    pagina,
    onPaginaChange: setPagina,
    loading: isLoading,
    error: isError,
    estado,
    onEstadoChange: setEstado,
    onDecidir: (ids, accept) => decidir(ids, accept),
  });
}

/** El hook con «Deshacer» a mano: en la app lo ofrece el toast, no la cola. */
function ColaConDeshacer({ onCommitError }: { onCommitError?: (mensaje: string) => void }) {
  const { items, decidir, deshacer } = useReviewQueue({ enabled: true, onCommitError });
  return (
    <>
      {items.map((item) => (
        <p key={item.id}>{item.nombre_original}</p>
      ))}
      <button onClick={() => decidir([1], true)}>Unir la primera</button>
      <button onClick={deshacer}>Deshacer</button>
    </>
  );
}

const pintar = (ui: React.ReactElement = <ColaEnVivo />) => render(ui, { wrapper: conProveedores() });
const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const cerrarVentana = () => vi.advanceTimersByTimeAsync(UNDO_MS + 10);

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  fetchWithAuth.mockResolvedValue({ items: ITEMS, total: ITEMS.length });
});

it.each([
  ["dos NIF iguales no son conflicto", INDRA, false],
  ["dos NIF que se contradicen, sí", AYESA, true],
  ["un NIF que la fuente no trae es ausencia, no contradicción", BABEL, false],
])("nifEnConflicto: %s", (_, item, conflicto) => {
  expect(nifEnConflicto(item)).toBe(conflicto);
});

describe("ventana de deshacer", () => {
  const PRIMERA = "INDRA SISTEMAS S.A";

  async function decidirLaPrimera(onCommitError?: (mensaje: string) => void) {
    const { unmount } = pintar(<ColaConDeshacer onCommitError={onCommitError} />);
    await screen.findByText(PRIMERA);
    pulsar("Unir la primera");
    expect(screen.queryByText(PRIMERA)).toBeNull();
    expect(apiMutate).not.toHaveBeenCalled();
    return unmount;
  }

  it("deshacer dentro del plazo devuelve la fila y no escribe nada, tampoco al vencer", async () => {
    await decidirLaPrimera();
    pulsar("Deshacer");
    expect(screen.getByText(PRIMERA)).toBeInTheDocument();

    await act(cerrarVentana);
    expect(apiMutate).not.toHaveBeenCalled();
  });

  it("salir de la pantalla dentro del plazo manda la decisión, no la pierde", async () => {
    const unmount = await decidirLaPrimera();
    unmount();
    expect(apiMutate.mock.calls).toEqual([["POST", RUTA, { ids: [1], accept: true }]]);
  });

  it("si otra persona la decidió antes, se dice y la fila no vuelve", async () => {
    const onCommitError = vi.fn();
    await decidirLaPrimera(onCommitError);
    apiMutate.mockResolvedValueOnce({ resueltas: [], omitidas: [1] });

    await act(cerrarVentana);

    expect(onCommitError.mock.calls).toEqual([["Una empresa ya estaba decidida · se queda como estaba"]]);
    expect(screen.queryByText(PRIMERA)).toBeNull();
  });

  it("si la escritura falla, la fila vuelve y se avisa una vez", async () => {
    const onCommitError = vi.fn();
    await decidirLaPrimera(onCommitError);
    apiMutate.mockRejectedValueOnce(new ApiError(500, "caída"));

    await act(cerrarVentana);

    expect(apiMutate).toHaveBeenCalledTimes(1);
    expect(onCommitError).toHaveBeenCalledTimes(1);
    expect(screen.getByText(PRIMERA)).toBeInTheDocument();
  });
});

describe("cola de revisión", () => {
  it("saca la fila al decidir, pero no escribe hasta cerrar la ventana", async () => {
    pintar();
    // «Unir» y «Nueva» con texto: cada clic reescribe el maestro.
    const unir = await screen.findAllByRole("button", { name: "Unir" });
    expect(unir).toHaveLength(3);
    expect(screen.getAllByRole("button", { name: "Nueva" })).toHaveLength(3);

    fireEvent.click(unir[0]);

    await waitFor(() => expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(2));
    expect(apiMutate).not.toHaveBeenCalled();

    await cerrarVentana();
    expect(apiMutate).toHaveBeenCalledWith("POST", RUTA, { ids: [1], accept: true });
  });

  it("«Unir los ≥ 90 %» pide confirmación antes de tocar el lote", async () => {
    pintar();
    const boton = await screen.findByRole("button", { name: /Unir los ≥ 90 %/ });
    // Dos de los tres matches pasan del umbral.
    expect(boton).toHaveTextContent("(2)");

    fireEvent.click(boton);
    expect(apiMutate).not.toHaveBeenCalled();
    expect(screen.getByText(/Se recalculan importe resuelto y cuotas/)).toBeInTheDocument();

    pulsar("Unir todos");
    await cerrarVentana();
    // El lote es una petición: con una por fila, una página agotaba el límite por minuto.
    expect(apiMutate.mock.calls).toEqual([["POST", RUTA, { ids: [1, 3], accept: true }]]);
  });

  it("cancelar el lote no decide nada", async () => {
    pintar();
    fireEvent.click(await screen.findByRole("button", { name: /Unir los ≥ 90 %/ }));
    pulsar("Cancelar");

    await cerrarVentana();
    expect(apiMutate).not.toHaveBeenCalled();
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(3);
  });

  it("el filtro de confianza recorta la lista sin decidir por nadie", () => {
    pintar(cola({ filtro: "doubt" }));
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(1);
    expect(screen.getByText(/1 de 3 coincidencias dudosas/)).toBeInTheDocument();
  });

  it("un filtro sin resultados distingue «cola vacía» de «nada en este filtro»", () => {
    pintar(cola({ filtro: "safe" }));
    expect(screen.queryByText("Cola vacía")).not.toBeInTheDocument();

    cleanup();
    pintar(cola({ items: [] }));
    expect(screen.getByText("Cola vacía")).toBeInTheDocument();
  });

  it("lo que decidió una regla se consulta con su motivo y se cambia por lo contrario", async () => {
    const automaticas: ReviewItem[] = [
      { ...INDRA, status: "accepted", regla: "nif_compatible" },
      { ...AYESA, status: "rejected", regla: "nif_distinto" },
      { ...BABEL, status: "rejected", regla: "mezcla_sin_separar" },
    ];
    fetchWithAuth.mockImplementation((url: string) =>
      Promise.resolve(url.includes("estado=automaticas") ? { items: automaticas, total: 3 } : { items: [], total: 0 }),
    );
    pintar();
    await screen.findByText("Cola vacía");
    pulsar("Automáticas");

    expect(await screen.findByText("El NIF coincide en lo visible")).toBeInTheDocument();
    expect(screen.getByText("Los dos NIF son distintos")).toBeInTheDocument();
    expect(screen.getByText("La otra ficha mezcla empresas")).toBeInTheDocument();
    // Ya está decidido: ni similitud que filtrar ni lote que unir.
    expect(screen.queryByRole("button", { name: /90 %/ })).not.toBeInTheDocument();
    // Un botón por fila, el contrario de lo que se hizo.
    expect(screen.getAllByRole("button", { name: "Unir" })).toHaveLength(2);
    pulsar("Separar");
    await cerrarVentana();
    expect(apiMutate).toHaveBeenCalledWith("POST", RUTA, { ids: [1], accept: false });
  });

  it("todas las decisiones automáticas se alcanzan: total real, páginas y solo lo que se unió", async () => {
    const fila = (id: number): ReviewItem => ({
      ...INDRA,
      id,
      nombre_original: `Empresa ${id}`,
      status: "accepted",
      regla: "sin_nif",
    });
    let total = 201;
    fetchWithAuth.mockImplementation(async (url: string) => {
      const pedido = new URL(url, "http://localhost").searchParams;
      if (pedido.get("estado") === "pendientes") return { items: [], total: 0 };
      const desde = Number(pedido.get("offset"));
      const cuantas = Math.max(0, Math.min(100, total - desde));
      return { items: Array.from({ length: cuantas }, (_, i) => fila(desde + i + 1)), total };
    });
    pintar();
    await screen.findByText("Cola vacía");
    pulsar("Automáticas");
    expect(await screen.findByText("201 decisiones sin revisar")).toBeInTheDocument();

    pulsar("3");
    expect(await screen.findByText("Empresa 201")).toBeInTheDocument();

    // Al deshacer la única de la última página, se vuelve a la que queda.
    total = 200;
    pulsar("Separar");
    await cerrarVentana();
    expect(await screen.findByText("Empresa 101")).toBeInTheDocument();

    pulsar("Unidas");
    await waitFor(() => expect(fetchWithAuth.mock.lastCall?.[0]).toContain("offset=0&estado=unidas"));
  });

  it("el error de la cola es del bloque y ofrece reintentar", () => {
    const onRetry = vi.fn();
    const error = new ApiError(500, "Internal Server Error", undefined, "GET /api/v1/empresas/reviews");
    pintar(cola({ items: [], error, onRetry }));
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo cargar la cola de revisión");
    // La ruta va plegada en el «Detalle técnico», no a la vista.
    expect(screen.getByText(/500 · GET \/api\/v1\/empresas\/reviews/).closest("details")).not.toBeNull();
    pulsar(/Reintentar/);
    expect(onRetry).toHaveBeenCalled();
  });
});
