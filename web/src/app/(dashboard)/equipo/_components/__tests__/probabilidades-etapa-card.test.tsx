/** Edición de `probabilidades_etapa`: las etapas y sus valores por defecto salen de la respuesta. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";
import { ProbabilidadesEtapaCard } from "../probabilidades-etapa-card";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const AJUSTES = {
  organization_id: 7,
  tecnologias: ["SAP"],
  probabilidades_etapa: { preparing: 70 },
  probabilidades_etapa_default: { submitted: 60, identified: 10, qualifying: 20, go_no_go: 30, preparing: 50 },
};

/** Pinta la tarjeta; `servidor.ajustes` es lo guardado, que otro puede cambiar entretanto. */
function pintar({ canManage = true } = {}) {
  const servidor: { ajustes: object } = { ajustes: AJUSTES };
  const fetchMock = vi.fn(async (..._llamada: unknown[]) => jsonResponse(servidor.ajustes));
  vi.stubGlobal("fetch", fetchMock);
  render(<ProbabilidadesEtapaCard organizationId={7} canManage={canManage} />, { wrapper: conProveedores() });
  return { servidor, puts: () => fetchMock.mock.calls.filter((llamada) => callMethod(llamada) === "PUT") };
}

const guardar = () => fireEvent.click(screen.getByRole("button", { name: /Guardar probabilidades/ }));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ProbabilidadesEtapaCard", () => {
  it("pinta las etapas del backend en el orden del workflow, con el default como pista", async () => {
    pintar();
    expect(await screen.findByLabelText("Preparando oferta (%)")).toHaveValue("70");
    const identificada = screen.getByLabelText("Identificada (%)");
    expect(identificada).toHaveValue("");
    expect(identificada).toHaveAttribute("placeholder", "10 (por defecto)");
    expect(screen.getAllByText(/\(%\)$/).map((el) => el.textContent)).toEqual([
      "Identificada (%)",
      "En cualificación (%)",
      "Decisión (%)",
      "Preparando oferta (%)",
      "Presentada (%)",
    ]);
  });

  it("guarda sólo las probabilidades, sin las vacías y con las que otro cambió mientras tanto", async () => {
    const { servidor, puts } = pintar();
    fireEvent.change(await screen.findByLabelText("Presentada (%)"), { target: { value: "75" } });
    fireEvent.change(screen.getByLabelText("Preparando oferta (%)"), { target: { value: "" } });
    // Otro administrador guarda con este formulario ya abierto.
    const probabilidades_etapa = { preparing: 70, identified: 5 };
    servidor.ajustes = { ...AJUSTES, probabilidades_etapa, tecnologias: ["ORACLE"] };
    guardar();

    await waitFor(() => expect(puts()).toHaveLength(1));
    const [put] = puts();
    expect(callUrl(put)).toBe("/api/v1/organizations/7/settings");
    expect(JSON.parse(String((put[1] as RequestInit).body))).toEqual({
      probabilidades_etapa: { identified: 5, submitted: 75 },
    });
  });

  it("un porcentaje fuera de 0-100 se explica bajo su campo y no llama a la API", async () => {
    const { puts } = pintar();
    const campo = await screen.findByLabelText("Decisión (%)");
    fireEvent.change(campo, { target: { value: "150" } });
    guardar();

    expect(await screen.findByText("Escribe un número entero entre 0 y 100.")).toBeInTheDocument();
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(puts()).toHaveLength(0);
  });

  it("sin permiso se lee pero no se ofrece guardar", async () => {
    pintar({ canManage: false });
    expect(await screen.findByLabelText("Preparando oferta (%)")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Guardar/ })).not.toBeInTheDocument();
    expect(screen.getByText("Solo un propietario o un administrador puede cambiarlas.")).toBeInTheDocument();
  });
});
