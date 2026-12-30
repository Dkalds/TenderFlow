import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

/** S3.3 (CU-17): la propuesta de pesos se enseña con su base y no se aplica sola. */

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Lo real salvo las dos llamadas: `ApiError` lo usa `getErrorMessage`.
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
}));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
}));

import { apiGet, apiMutate } from "@/lib/api-client";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { PesosPropuestosCard } from "../_components/pesos-propuestos-card";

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
  n_retiradas: 1,
  organization_id: 7,
  origen_pesos_actuales: "global",
  pesos_actuales: {},
  dimensiones: [],
  pesos_propuestos: null,
};

const PROPUESTA = {
  ...INSUFICIENTE,
  estado: "propuesta",
  n_cierres: 24,
  n_ganadas: 14,
  n_perdidas: 10,
  origen_pesos_actuales: "perfil",
  dimensiones: [
    { dimension: "importe", peso_actual: 20, peso_propuesto: 24, media_ganadas: 71, media_perdidas: 52, delta: 19 },
    { dimension: "afinidad", peso_actual: 15, peso_propuesto: 11, media_ganadas: 44, media_perdidas: 58, delta: -14 },
  ],
};

function renderCard(propuesta: unknown = PROPUESTA, bloqueada = false) {
  vi.mocked(apiGet).mockResolvedValue(propuesta);
  render(<PesosPropuestosCard bloqueada={bloqueada} />, { wrapper: conProveedores() });
}
const aplicar = async () => fireEvent.click(await screen.findByRole("button", { name: "Aplicar la propuesta" }));
const confirmar = () => fireEvent.click(screen.getByRole("button", { name: "¿Aplicar estos pesos a tu perfil?" }));

beforeEach(() => {
  vi.mocked(apiMutate).mockResolvedValue({ pesos: {}, n_cierres: 24, organization_id: 7, visibility: "private" });
});

describe("pesos propuestos en /mi-perfil", () => {
  it("con pocas decisiones dice cuántas faltan, de cierres y de triaje, en vez de esconderse", async () => {
    renderCard(INSUFICIENTE);

    const texto = await screen.findByText(/Todavía no hay base/);
    expect(texto).toHaveTextContent(/20\s*cierres con desglose sellado \(llevas 7\)/);
    expect(texto).toHaveTextContent(/10\s*oportunidades abiertas y 10 señales descartadas/);
    expect(texto).toHaveTextContent(/\(llevas 3 y\s*2\)/);
    expect(texto).toHaveTextContent(/oportunidades retiradas por no encajar.*\(llevas 1\)/);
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
    renderCard({ ...PROPUESTA, fuente: "triaje", n_cierres: 5, n_abiertas: 14, n_descartadas: 11, n_retiradas: 3 });

    expect(
      await screen.findByText(
        /tu triaje: 14 oportunidades abiertas y 11 señales descartadas \(3 son oportunidades retiradas por no encajar/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/Media en abiertas 71 · en descartadas 52 \(diferencia 19\)/)).toBeInTheDocument();
    expect(screen.queryByText(/ganadas/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aplicar la propuesta" })).toBeInTheDocument();
  });

  it("aplicar exige confirmación, se puede cancelar y no manda pesos en el cuerpo", async () => {
    renderCard();

    await aplicar();
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    await aplicar();
    expect(apiMutate).not.toHaveBeenCalled();

    confirmar();
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    // Sin tercer argumento: los pesos los recalcula el backend.
    expect(vi.mocked(apiMutate).mock.calls).toEqual([
      ["POST", "/api/v1/pursuits/weights-proposal/apply?organization_id=7"],
    ]);
  });

  it("un fallo al aplicar se dice una vez y no se cuenta como aplicado", async () => {
    vi.mocked(apiMutate).mockRejectedValue(new Error("403"));
    renderCard();

    await aplicar();
    confirmar();

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("No se pudieron aplicar los pesos", { description: "403" }),
    );
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("si el backend no contesta, la tarjeta no inventa una propuesta", async () => {
    vi.mocked(apiGet).mockRejectedValue(new Error("500"));
    render(<PesosPropuestosCard />, { wrapper: conProveedores() });

    expect(await screen.findByText(/No se pudo calcular la propuesta de pesos/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Aplicar/ })).not.toBeInTheDocument();
  });

  it("con cambios sin guardar en el formulario no deja aplicar y dice por qué", async () => {
    renderCard(PROPUESTA, true);

    await aplicar();
    expect(screen.getByRole("button", { name: "Aplicar la propuesta" })).toBeDisabled();
    expect(screen.getByText(/Guarda o descarta antes tus cambios/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /¿Aplicar estos pesos/ })).not.toBeInTheDocument();
    expect(apiMutate).not.toHaveBeenCalled();
  });
});
