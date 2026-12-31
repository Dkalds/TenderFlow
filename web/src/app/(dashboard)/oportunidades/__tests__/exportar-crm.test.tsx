/** F6.3 — la descarga del tablero para el CRM pasa por `triggerDownload`, que mira el estado y la mide. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { triggerDownload, errorToast } = vi.hoisted(() => ({
  triggerDownload: vi.fn(async () => undefined),
  errorToast: vi.fn(),
}));

vi.mock("@/lib/export", () => ({ triggerDownload }));
vi.mock("@/lib/toast", () => ({ toast: { error: errorToast } }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 21,
}));

import { TooltipProvider } from "@/components/ui/tooltip";
import { ExportarCrm, urlExportCrm } from "../_components/exportar-crm";

describe("ExportarCrm", () => {
  it("descarga el CSV del CRM con la organización activa", async () => {
    render(<ExportarCrm />, { wrapper: TooltipProvider });

    fireEvent.click(screen.getByRole("button", { name: "Exportar a CRM" }));

    await waitFor(() => expect(triggerDownload).toHaveBeenCalledWith("/api/v1/exports/crm?organization_id=21"));
    expect(await screen.findByRole("button", { name: "Exportar a CRM" })).toBeEnabled();
  });

  it("si el código de descarga no llega, lo dice y el botón vuelve", async () => {
    triggerDownload.mockRejectedValueOnce(new Error("Failed to load chunk"));
    render(<ExportarCrm />, { wrapper: TooltipProvider });

    fireEvent.click(screen.getByRole("button", { name: "Exportar a CRM" }));

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith("No se pudo descargar el fichero", expect.anything()));
    expect(await screen.findByRole("button", { name: "Exportar a CRM" })).toBeEnabled();
  });

  it("sin organización activa no manda ninguna", () => {
    expect(urlExportCrm(null)).toBe("/api/v1/exports/crm");
  });
});
