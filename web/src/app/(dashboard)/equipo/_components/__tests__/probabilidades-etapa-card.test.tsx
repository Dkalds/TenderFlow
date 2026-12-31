/** Edición de `probabilidades_etapa`: las etapas y sus valores por defecto salen de la respuesta. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { escrituras, servir } from "@/test/respuesta-api";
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
  const fetchMock = servir(() => servidor.ajustes);
  render(<ProbabilidadesEtapaCard organizationId={7} canManage={canManage} />, { wrapper: conProveedores() });
  return { servidor, fetchMock };
}

const guardar = () => fireEvent.click(screen.getByRole("button", { name: /Guardar probabilidades/ }));

describe("ProbabilidadesEtapaCard", () => {
  it("pinta las etapas del backend en el orden del workflow, con el default como pista", async () => {
    pintar();
    expect(await screen.findByLabelText("Preparando oferta (%)")).toHaveValue("70");
    // Sin cambios no hay nada que guardar.
    expect(screen.getByRole("button", { name: /Guardar probabilidades/ })).toBeDisabled();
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
    const { servidor, fetchMock } = pintar();
    fireEvent.change(await screen.findByLabelText("Presentada (%)"), { target: { value: "75" } });
    fireEvent.change(screen.getByLabelText("Preparando oferta (%)"), { target: { value: "" } });
    // Otro administrador guarda con este formulario ya abierto.
    const probabilidades_etapa = { preparing: 70, identified: 5 };
    servidor.ajustes = { ...AJUSTES, probabilidades_etapa, tecnologias: ["ORACLE"] };
    guardar();

    const guardado = { probabilidades_etapa: { identified: 5, submitted: 75 } };
    await waitFor(() => expect(escrituras(fetchMock)).toEqual([["PUT", "/api/v1/organizations/7/settings", guardado]]));
  });

  it("un porcentaje fuera de 0-100 se explica bajo su campo y no llama a la API", async () => {
    const { fetchMock } = pintar();
    const campo = await screen.findByLabelText("Decisión (%)");
    fireEvent.change(campo, { target: { value: "150" } });
    guardar();

    expect(await screen.findByText("Escribe un número entero entre 0 y 100.")).toBeInTheDocument();
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("sin permiso se lee pero no se ofrece guardar", async () => {
    pintar({ canManage: false });
    expect(await screen.findByLabelText("Preparando oferta (%)")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Guardar/ })).not.toBeInTheDocument();
    expect(screen.getByText("Solo un propietario o un administrador puede cambiarlas.")).toBeInTheDocument();
  });
});
