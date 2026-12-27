import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { DialogoCierre } from "../_components/dialogo-cierre";

const pursuit = {
  id: 9,
  organization_id: 7,
  licitacion_id: "2026/0410",
  tender_title: "Plataforma de gestión documental",
  status: "submitted",
  decision: "go",
  outcome: "pending",
  version: 4,
} as Pursuit;

describe("DialogoCierre", () => {
  it("ofrece solo los resultados que el flujo permite", () => {
    render(
      <DialogoCierre
        pursuit={pursuit}
        resultados={["withdrawn"]}
        onCancelar={vi.fn()}
        onConfirmar={vi.fn()}
      />,
    );
    expect(screen.getByText("Retirar la oportunidad")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ganada" })).not.toBeInTheDocument();
    // Retirar sigue pidiendo el motivo: sin él, el botón no se habilita.
    expect(screen.getByRole("button", { name: "Retirar" })).toBeDisabled();
  });

  it("perder y retirarse ofrecen cada uno sus causas", () => {
    render(<DialogoCierre pursuit={pursuit} onCancelar={vi.fn()} onConfirmar={vi.fn()} />);
    const causas = () => {
      fireEvent.keyDown(screen.getByRole("combobox", { name: "Motivo del cierre" }), { key: "Enter" });
      const nombres = screen.getAllByRole("option").map((opcion) => opcion.textContent);
      fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
      return nombres;
    };

    fireEvent.click(screen.getByRole("button", { name: "Perdida" }));
    expect(causas()).toContain("Precio");
    fireEvent.click(screen.getByRole("button", { name: "Retirada" }));
    const deRetirada = causas();
    expect(deRetirada).toContain("Sin capacidad");
    expect(deRetirada).not.toContain("Precio");
  });

  it("al ganar pide el importe adjudicado en vez de un motivo de pérdida", () => {
    const onConfirmar = vi.fn();
    render(<DialogoCierre pursuit={pursuit} onCancelar={vi.fn()} onConfirmar={onConfirmar} />);

    fireEvent.click(screen.getByRole("button", { name: "Ganada" }));
    expect(screen.queryByRole("combobox", { name: "Motivo del cierre" })).not.toBeInTheDocument();
    const cerrar = screen.getByRole("button", { name: "Confirmar cierre" });
    expect(cerrar).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Importe adjudicado (€)"), {
      target: { value: "2.080.000" },
    });
    fireEvent.click(cerrar);

    expect(onConfirmar).toHaveBeenCalledWith({
      status: "won",
      outcome: "won",
      awarded_amount_eur: 2080000,
      expected_version: 4,
    });
  });

  it("propone la fecha publicada de la adjudicación y la manda con el cierre", () => {
    const onConfirmar = vi.fn();
    const adjudicada = {
      ...pursuit,
      submitted_at: "2026-05-04T10:00:00Z",
      adjudicacion: { fecha_adjudicacion: "2026-06-15" },
    } as Pursuit;
    render(<DialogoCierre pursuit={adjudicada} onCancelar={vi.fn()} onConfirmar={onConfirmar} />);

    // Retirarse no tiene fecha que averiguar.
    fireEvent.click(screen.getByRole("button", { name: "Retirada" }));
    expect(screen.queryByLabelText("Resuelta el")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Ganada" }));
    expect(screen.getByLabelText("Resuelta el")).toHaveValue("2026-06-15");
    expect(screen.getByLabelText("Presentada el")).toHaveValue("2026-05-04");
    fireEvent.change(screen.getByLabelText("Importe adjudicado (€)"), { target: { value: "1000" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar cierre" }));

    expect(onConfirmar).toHaveBeenCalledWith(
      expect.objectContaining({ fecha_cierre: "2026-06-15", expected_version: 4 }),
    );
    // La presentación no se tocó: no viaja como corrección.
    expect(onConfirmar.mock.calls[0][0]).not.toHaveProperty("fecha_presentacion");
  });

  it("una fecha de cierre anterior a la presentación se explica y no deja cerrar", () => {
    render(
      <DialogoCierre
        pursuit={{ ...pursuit, submitted_at: "2026-05-04T10:00:00Z" } as Pursuit}
        onCancelar={vi.fn()}
        onConfirmar={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Ganada" }));
    fireEvent.change(screen.getByLabelText("Importe adjudicado (€)"), { target: { value: "1000" } });
    fireEvent.change(screen.getByLabelText("Resuelta el"), { target: { value: "2026-04-01" } });

    expect(screen.getByText(/Se resolvió antes de presentarla/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeDisabled();
  });
});
