/** F6.3 — la descarga del tablero para el CRM pasa por `triggerDownload`, que mira el estado y la mide. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { triggerDownload } = vi.hoisted(() => ({ triggerDownload: vi.fn(async () => undefined) }));

vi.mock("@/lib/export", () => ({ triggerDownload }));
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

  it("sin organización activa no manda ninguna", () => {
    expect(urlExportCrm(null)).toBe("/api/v1/exports/crm");
  });
});
