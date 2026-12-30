import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Pista } from "@/components/ui/pista";
import { conProveedores } from "@/test/proveedores";

describe("Pista", () => {
  it("engancha el elemento como disparador sin volverlo focusable", () => {
    render(
      <Pista contenido="Órgano de contratación completo">
        <span>Órgano de contrat…</span>
      </Pista>,
      { wrapper: conProveedores() },
    );
    const texto = screen.getByText("Órgano de contrat…");
    // Es el disparador (el tooltip le pone su estado)…
    expect(texto).toHaveAttribute("data-state", "closed");
    // …pero sigue fuera del orden de tabulación: una tabla no gana una parada por celda.
    expect(texto).not.toHaveAttribute("tabindex");
    expect(texto.tabIndex).toBe(-1);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([null, undefined, ""])("sin contenido (%s) devuelve el hijo tal cual", (contenido) => {
    // Sin proveedor a propósito: si montara un `Tooltip`, lanzaría.
    render(
      <Pista contenido={contenido}>
        <span>sin pista</span>
      </Pista>,
    );
    expect(screen.getByText("sin pista")).not.toHaveAttribute("data-state");
  });
});
