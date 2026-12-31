/**
 * Ops no afirma lo que no ha leído (ADR-014): una lectura que falla se dice como
 * fallo, con su «Reintentar», y no como su contrario.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { AccesosDinamicos } from "../_components/solicitudes-acceso/accesos-dinamicos";
import { DeliveriesPanel } from "../_components/webhooks/deliveries-panel";
import { fallo, montarOps } from "./montar-ops";

describe("lecturas caídas de Ops", () => {
  it("con el historial de entregas caído dice que falló, no «sin entregas»", async () => {
    montarOps(<DeliveriesPanel webhookId={3} organizationId={null} />, fallo);

    expect(await screen.findByText("No se pudo cargar el historial de entregas")).toBeInTheDocument();
    expect(screen.queryByText(/Sin entregas/)).not.toBeInTheDocument();
  });

  it("un fallo al leer los accesos no se confunde con «no hay concesiones»", () => {
    const onRetry = vi.fn();
    render(
      <AccesosDinamicos
        grants={undefined}
        isLoading={false}
        error={new Error("Failed to fetch")}
        onRetry={onRetry}
        revocando={false}
        onRevocar={() => {}}
        concediendo={false}
        onVolverAConceder={() => {}}
      />,
      { wrapper: conProveedores() },
    );

    expect(screen.getByRole("alert")).toHaveTextContent("No se pudieron cargar los accesos concedidos");
    expect(screen.queryByText(/No hay concesiones dinámicas/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
