import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

/**
 * S3.3 — la propuesta de pesos se enseña con su base y no se aplica sola.
 *
 * Las tres reglas que fija este suite son las del plan, y todas son de
 * producto: con menos de `minimo_cierres` no hay propuesta pero **sí** hay
 * tarjeta diciendo cuánto falta; la propuesta viaja con cuántas ganadas y
 * cuántas perdidas la sostienen; y aplicarla exige un clic explícito más su
 * confirmación, sin mandar pesos en el cuerpo (los recalcula el backend).
 */

// `vi.hoisted` y no dos `const` sueltos: la factoría de `vi.mock` se iza al
// principio del fichero y leería los dobles antes de que existan.
const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: toastError } }));

const apiGet = vi.hoisted(() => vi.fn());
const apiMutate = vi.hoisted(() => vi.fn());
// Lo real salvo las dos llamadas: `ApiError` lo usa `getErrorMessage` para
// redactar el fallo que pinta la tarjeta.
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet,
  apiMutate,
}));

vi.mock("@/hooks/use-organization", () => ({
  // Réplica de la real: `undefined` es «todavía no se sabe»; `null`, «no hay
  // ninguna», que sí es una respuesta y deja pasar la consulta.
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
}));

import { PesosPropuestosCard } from "@/app/(dashboard)/mi-perfil/_components/pesos-propuestos-card";
import { crearQueryClientDePrueba } from "@/test/query-client";

const INSUFICIENTE = {
  estado: "insuficiente",
  n_cierres: 7,
  n_ganadas: 4,
  n_perdidas: 3,
  minimo_cierres: 20,
  fuente: "cierres",
  minimo_triaje_por_lado: 10,
  n_abiertas: 3,
  n_descartadas: 2,
  organization_id: 7,
  origen_pesos_actuales: "global",
  pesos_actuales: {},
  dimensiones: [],
  pesos_propuestos: null,
};

const PROPUESTA = {
  estado: "propuesta",
  n_cierres: 24,
  n_ganadas: 14,
  n_perdidas: 10,
  minimo_cierres: 20,
  fuente: "cierres",
  minimo_triaje_por_lado: 10,
  n_abiertas: 3,
  n_descartadas: 2,
  organization_id: 7,
  origen_pesos_actuales: "perfil",
  pesos_actuales: { importe: 20, afinidad: 15 },
  pesos_propuestos: { importe: 24, afinidad: 11 },
  dimensiones: [
    {
      dimension: "importe",
      peso_actual: 20,
      peso_propuesto: 24,
      media_ganadas: 71,
      media_perdidas: 52,
      delta: 19,
    },
    {
      dimension: "afinidad",
      peso_actual: 15,
      peso_propuesto: 11,
      media_ganadas: 44,
      media_perdidas: 58,
      delta: -14,
    },
  ],
};

function renderCard(propuesta: unknown = PROPUESTA, bloqueada = false) {
  apiGet.mockResolvedValue(propuesta);
  // Con el aviso global de mutaciones: el fallo lo dice él (D6).
  const qc = crearQueryClientDePrueba();
  return render(
    <QueryClientProvider client={qc}>
      <PesosPropuestosCard bloqueada={bloqueada} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  apiGet.mockReset();
  apiMutate.mockReset();
  apiMutate.mockResolvedValue({ pesos: {}, n_cierres: 24, organization_id: 7, visibility: "private" });
  toastSuccess.mockClear();
  toastError.mockClear();
});

afterEach(() => {
  cleanup();
});

describe("pesos propuestos en /mi-perfil", () => {
  it("con pocas decisiones dice cuántas faltan, de cierres y de triaje, en vez de esconderse", async () => {
    renderCard(INSUFICIENTE);

    const texto = await screen.findByText(/Todavía no hay base/);
    expect(texto).toHaveTextContent(/20\s*cierres con desglose sellado \(llevas 7\)/);
    expect(texto).toHaveTextContent(/10\s*oportunidades abiertas y 10 señales descartadas/);
    expect(texto).toHaveTextContent(/\(llevas 3 y\s*2\)/);
    // Y no se ofrece aplicar nada: no hay propuesta que aplicar.
    expect(screen.queryByRole("button", { name: /Aplicar la propuesta/ })).not.toBeInTheDocument();
  });

  it("enseña la propuesta con su base y el salto por dimensión", async () => {
    renderCard();

    expect(await screen.findByText(/24 cierres con desglose sellado/)).toBeInTheDocument();
    expect(screen.getByText(/14 ganadas y 10 perdidas/)).toBeInTheDocument();
    expect(screen.getByText("Importe")).toBeInTheDocument();
    expect(screen.getByText("24")).toBeInTheDocument();
    expect(screen.getByText(/Media en ganadas 71 · en perdidas 52 \(diferencia 19\)/)).toBeInTheDocument();
  });

  it("con pocos cierres la propuesta del triaje rotula abiertas y descartadas", async () => {
    // CU-17
    renderCard({
      ...PROPUESTA,
      fuente: "triaje",
      n_cierres: 5,
      n_ganadas: 3,
      n_perdidas: 2,
      n_abiertas: 14,
      n_descartadas: 11,
    });

    expect(
      await screen.findByText(/tu triaje: 14 oportunidades abiertas y 11 señales descartadas/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Media en abiertas 71 · en descartadas 52 \(diferencia 19\)/)).toBeInTheDocument();
    expect(screen.queryByText(/ganadas/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aplicar la propuesta" })).toBeInTheDocument();
  });

  it("aplicar exige confirmación y no manda pesos en el cuerpo", async () => {
    renderCard();

    fireEvent.click(await screen.findByRole("button", { name: "Aplicar la propuesta" }));
    // El primer clic no escribe: pide confirmación.
    expect(apiMutate).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "¿Aplicar estos pesos a tu perfil?" }));

    await waitFor(() => expect(apiMutate).toHaveBeenCalled());
    expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/pursuits/weights-proposal/apply?organization_id=7");
    // Dos argumentos: el cuerpo no existe. Los pesos los recalcula el backend.
    expect(apiMutate.mock.calls[0]).toHaveLength(2);
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
  });

  it("cancelar la confirmación no escribe nada", async () => {
    renderCard();

    fireEvent.click(await screen.findByRole("button", { name: "Aplicar la propuesta" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));

    expect(apiMutate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Aplicar la propuesta" })).toBeInTheDocument();
  });

  it("un fallo al aplicar se dice y no se cuenta como aplicado", async () => {
    apiMutate.mockRejectedValue(new Error("403"));
    renderCard();

    fireEvent.click(await screen.findByRole("button", { name: "Aplicar la propuesta" }));
    fireEvent.click(screen.getByRole("button", { name: "¿Aplicar estos pesos a tu perfil?" }));

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("No se pudieron aplicar los pesos", { description: "403" }),
    );
    expect(toastError).toHaveBeenCalledTimes(1);
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  it("si el backend no contesta, la tarjeta no inventa una propuesta", async () => {
    apiGet.mockRejectedValue(new Error("500"));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={qc}>
        <PesosPropuestosCard />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/No se pudo calcular la propuesta de pesos/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Aplicar/ })).not.toBeInTheDocument();
  });
});

describe("pesos propuestos con cambios sin guardar en el formulario", () => {
  it("no deja aplicar y dice por qué", async () => {
    // Aplicar recarga el perfil y el formulario se reinicia con él: lo que no
    // se hubiera guardado (unas palabras clave recién añadidas) se perdía.
    renderCard(PROPUESTA, true);

    const aplicar = await screen.findByRole("button", { name: "Aplicar la propuesta" });
    expect(aplicar).toBeDisabled();
    expect(screen.getByText(/Guarda o descarta antes tus cambios/)).toBeInTheDocument();

    fireEvent.click(aplicar);
    expect(screen.queryByRole("button", { name: /¿Aplicar estos pesos/ })).not.toBeInTheDocument();
    expect(apiMutate).not.toHaveBeenCalled();
  });
});
