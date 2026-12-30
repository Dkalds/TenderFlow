/**
 * Tests del selector de organización activa (`components/layout/selector-organizacion.tsx`).
 *
 * Elegir otra decide de qué equipo son los datos que se ven y se escriben.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

const setActiveOrganizationId = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-organization", () => ({
  useOrganizations: () => ({
    isLoading: false,
    data: [
      { id: 1, name: "Acme", role: "admin", is_personal: false },
      { id: 7, name: "Beta", role: "member", is_personal: false },
    ],
  }),
  useActiveOrganizationId: () => 1,
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId }),
}));

import { SelectorOrganizacion } from "@/components/layout/selector-organizacion";

beforeEach(() => {
  setActiveOrganizationId.mockClear();
});

describe("SelectorOrganizacion", () => {
  it("elegir otra organización la activa por su id numérico", async () => {
    render(<SelectorOrganizacion />);
    const selector = screen.getByRole("combobox", { name: "Organización activa" });
    expect(selector).toHaveTextContent("Acme · Administrador");

    fireEvent.click(selector);
    fireEvent.click(await screen.findByRole("option", { name: "Beta · Miembro" }));

    expect(setActiveOrganizationId).toHaveBeenCalledTimes(1);
    expect(setActiveOrganizationId).toHaveBeenCalledWith(7);
  });
});
