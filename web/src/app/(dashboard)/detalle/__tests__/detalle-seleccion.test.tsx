/**
 * La barra flotante de selección. En móvil la cabecera de la tabla no se pinta,
 * así que «seleccionar todas las filas de la página» vive aquí, solo por debajo
 * de `md`: en escritorio ya lo da la casilla de la cabecera.
 */
import { describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { DetalleSeleccion } from "../_components/detalle-seleccion";

function pintar(seleccionadas: number, todasLaPagina = false) {
  const onAlternarPagina = vi.fn();
  render(
    <DetalleSeleccion
      seleccionadas={seleccionadas}
      todasLaPagina={todasLaPagina}
      onAlternarPagina={onAlternarPagina}
      onComparar={vi.fn()}
      onExportar={vi.fn()}
      onSeguir={vi.fn()}
      onLimpiar={vi.fn()}
    />,
    { wrapper: TooltipProvider },
  );
  return onAlternarPagina;
}

const casilla = () => screen.getByRole("checkbox", { name: "Seleccionar todas las filas de la página" });

describe("DetalleSeleccion", () => {
  it("no se pinta sin filas marcadas", () => {
    pintar(0);
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("ofrece seleccionar toda la página, solo por debajo de md", () => {
    const onAlternarPagina = pintar(2);
    expect(casilla()).toHaveAttribute("aria-checked", "false");
    // Diana de 44 px con el dedo (DESIGN.md, «Dianas táctiles»).
    expect(casilla()).toHaveClass("md:hidden", "diana-tactil");
    fireEvent.click(casilla());
    expect(onAlternarPagina).toHaveBeenCalledOnce();
  });

  it("sigue hasta 50 de una vez, y con más el botón dice el máximo", () => {
    pintar(50);
    expect(screen.getByRole("button", { name: "Seguir" })).toBeEnabled();
    cleanup();
    pintar(51);
    expect(screen.getByRole("button", { name: "Seguir (máximo 50)" })).toBeDisabled();
  });

  it("al desmarcar la página, limpiar o seguir, lleva el foco a la fila del cursor antes de desaparecer", () => {
    const fila = document.createElement("div");
    fila.dataset.detalleRow = "cursor";
    fila.tabIndex = 0;
    document.body.append(fila);
    try {
      pintar(3, true);
      expect(casilla()).toHaveAttribute("aria-checked", "true");
      fireEvent.click(casilla());
      expect(fila).toHaveFocus();

      for (const boton of [
        screen.getAllByRole("button", { name: "Limpiar selección" })[0],
        screen.getByText("Seguir"),
      ]) {
        fila.blur();
        fireEvent.click(boton);
        expect(fila).toHaveFocus();
      }
    } finally {
      fila.remove();
    }
  });

  it("en móvil la X va en el DOM donde se ve: tras el recuento, antes de las acciones", () => {
    pintar(2);
    const [movil, escritorio] = screen.getAllByRole("button", { name: "Limpiar selección" });
    expect(movil).toHaveClass("md:hidden");
    expect(escritorio).toHaveClass("max-md:hidden");
    const comparar = screen.getByRole("button", { name: "Comparar (2)" });
    expect(movil.compareDocumentPosition(comparar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(escritorio.compareDocumentPosition(comparar) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  });
});
