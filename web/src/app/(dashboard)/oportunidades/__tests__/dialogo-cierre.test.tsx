import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { DialogoCierre } from "../_components/dialogo-cierre";
import { oportunidad } from "./oportunidad";

function pintar(cambios: Partial<Pursuit> = {}, resultados?: Parameters<typeof DialogoCierre>[0]["resultados"]) {
  const onConfirmar = vi.fn();
  render(
    <DialogoCierre
      pursuit={oportunidad({ status: "submitted", decision: "go", ...cambios })}
      resultados={resultados}
      onCancelar={vi.fn()}
      onConfirmar={onConfirmar}
    />,
  );
  return onConfirmar;
}

const pulsar = (nombre: string) => fireEvent.click(screen.getByRole("button", { name: nombre }));
const escribir = (etiqueta: string, value: string) =>
  fireEvent.change(screen.getByLabelText(etiqueta), { target: { value } });

// CU-06: retirar pide siempre la causa.
describe("DialogoCierre", () => {
  it("ofrece solo los resultados que el flujo permite", () => {
    const onConfirmar = pintar({}, ["withdrawn"]);
    expect(screen.getByText("Retirar la oportunidad")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ganada" })).not.toBeInTheDocument();
    // Retirar sigue pidiendo la causa: sin ella, el botón no se habilita.
    expect(screen.getByRole("button", { name: "Retirar" })).toBeDisabled();

    // Con un clic basta: la nota es opcional y vacía no viaja.
    pulsar("No encaja");
    pulsar("Retirar");
    expect(onConfirmar).toHaveBeenCalledWith({
      status: "withdrawn",
      outcome: "cancelled",
      outcome_reason_code: "no_encaja",
      expected_version: 4,
    });
  });

  it("perder y retirarse ofrecen cada uno sus causas", () => {
    const onConfirmar = pintar();
    pulsar("Retirada");
    expect(screen.queryByRole("button", { name: "Precio" })).not.toBeInTheDocument();
    pulsar("Sin capacidad");

    // La causa de la retirada no pasa por motivo de la pérdida.
    pulsar("Perdida");
    expect(screen.queryByRole("button", { name: "Sin capacidad" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeDisabled();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Motivo del cierre" }), { key: "Enter" });
    fireEvent.click(screen.getByRole("option", { name: "Precio" }));
    pulsar("Confirmar cierre");
    expect(onConfirmar).toHaveBeenCalledWith(
      expect.objectContaining({ status: "lost", outcome: "lost", outcome_reason_code: "precio" }),
    );
  });

  it("al ganar pide el importe adjudicado en vez de un motivo de pérdida", () => {
    const onConfirmar = pintar();
    pulsar("Ganada");
    expect(screen.queryByRole("combobox", { name: "Motivo del cierre" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeDisabled();

    escribir("Importe adjudicado (€)", "2.080.000");
    pulsar("Confirmar cierre");
    expect(onConfirmar).toHaveBeenCalledWith({
      status: "won",
      outcome: "won",
      awarded_amount_eur: 2080000,
      expected_version: 4,
    });
  });

  it("propone la fecha publicada de la adjudicación y la manda con el cierre", () => {
    const onConfirmar = pintar({
      submitted_at: "2026-05-04T10:00:00Z",
      adjudicacion: { fecha_adjudicacion: "2026-06-15" } as Pursuit["adjudicacion"],
    });
    // Retirarse no tiene fecha que averiguar.
    pulsar("Retirada");
    expect(screen.queryByLabelText("Resuelta el")).not.toBeInTheDocument();

    pulsar("Ganada");
    expect(screen.getByLabelText("Resuelta el")).toHaveValue("2026-06-15");
    expect(screen.getByLabelText("Presentada el")).toHaveValue("2026-05-04");
    escribir("Importe adjudicado (€)", "1000");
    pulsar("Confirmar cierre");

    expect(onConfirmar).toHaveBeenCalledWith(
      expect.objectContaining({ fecha_cierre: "2026-06-15", expected_version: 4 }),
    );
    // La presentación no se tocó: no viaja como corrección.
    expect(onConfirmar.mock.calls[0][0]).not.toHaveProperty("fecha_presentacion");
  });

  it("una fecha de cierre anterior a la presentación se explica y no deja cerrar", () => {
    pintar({ submitted_at: "2026-05-04T10:00:00Z" });
    pulsar("Ganada");
    escribir("Importe adjudicado (€)", "1000");
    escribir("Resuelta el", "2026-04-01");

    expect(screen.getByText(/Se resolvió antes de presentarla/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeDisabled();
  });
});
