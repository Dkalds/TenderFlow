import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { PursuitEditor } from "@/components/pursuits/pursuit-editor";
import type { Pursuit } from "@/hooks/use-pursuits";
import { respuestaDeContrato } from "@/test/contrato";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const mutateAsync = vi.fn().mockResolvedValue({});
vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useUpdatePursuit: () => ({ mutateAsync, isPending: false }),
}));
vi.mock("@/hooks/use-organization", () => ({ useOrganizationMembers: () => ({ data: [] }) }));

const editor = (cambios: Partial<Pursuit>) => (
  <PursuitEditor pursuit={{ ...respuestaDeContrato("/api/v1/pursuits/{pursuit_id}"), version: 3, ...cambios }} />
);
// Por el nombre accesible: tiene que seguir siendo solo la etiqueta también con error, que va `aria-hidden`.
const precio = () => screen.getByRole("textbox", { name: "Oferta prevista, sin IVA (€)" });
const escribir = (campo: HTMLElement, value: string) => fireEvent.change(campo, { target: { value } });
const guardar = () => fireEvent.click(screen.getByRole("button", { name: /Guardar cambios/ }));

afterEach(() => mutateAsync.mockClear());

/** Validación por esquema de la ficha de oportunidad: un importe ilegible se explica bajo su campo. */
describe("PursuitEditor — esquema", () => {
  it("un precio ilegible no se guarda y el error queda enlazado sin entrar en el nombre", async () => {
    render(editor({ offer_price_eur: 1000 }));
    escribir(precio(), "12k");
    guardar();

    const error = await screen.findByText(/Escribe un importe en euros/);
    expect(error).toHaveAttribute("id", "pursuit-1-offer-price-error");
    expect(precio()).toHaveAttribute("aria-invalid", "true");
    expect(precio()).toHaveAttribute("aria-describedby", "pursuit-1-offer-price-error");
    expect(mutateAsync).not.toHaveBeenCalled();

    // Corregido, se revalida al escribir y se guarda.
    escribir(precio(), "1250,5");
    await waitFor(() => expect(precio()).not.toHaveAttribute("aria-invalid"));
    guardar();
    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({ offer_price_eur: 1250.5, awarded_amount_eur: null, expected_version: 3 }),
      ),
    );
  });

  it("el punto de los miles no divide la oferta, y la guardada se relee igual", async () => {
    // Tres decimales con punto se leerían como miles al volver a guardar.
    const { rerender } = render(editor({ offer_price_eur: 450.125 }));
    expect(precio()).toHaveValue("450,125");
    escribir(precio(), "450.000");
    guardar();
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith(expect.objectContaining({ offer_price_eur: 450000 })));

    rerender(editor({ offer_price_eur: 450000, version: 4 }));
    expect(precio()).toHaveValue("450000");
  });

  it("un importe adjudicado negativo se para en cliente", async () => {
    render(editor({ status: "won", decision: "go", decision_reason: "Encaja", outcome: "won" }));
    escribir(screen.getByLabelText("Importe adjudicado (€)"), "-10");
    guardar();

    expect(await screen.findByText(/Escribe un importe en euros/)).toHaveAttribute(
      "id",
      "pursuit-1-awarded-price-error",
    );
    expect(mutateAsync).not.toHaveBeenCalled();
  });
});
