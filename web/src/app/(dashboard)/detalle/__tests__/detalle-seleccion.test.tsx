/**
 * La barra flotante de selección. En móvil la cabecera de la tabla no se pinta,
 * así que «seleccionar todas las filas de la página» vive aquí, solo por debajo
 * de `md`: en escritorio ya lo da la casilla de la cabecera.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { DetalleSeleccion } from "../_components/detalle-seleccion";

function pintar(props: { seleccionadas: number; todasLaPagina?: boolean; onAlternarPagina?: () => void }) {
  render(
    <TooltipProvider>
      <DetalleSeleccion
        seleccionadas={props.seleccionadas}
        todasLaPagina={props.todasLaPagina ?? false}
        onAlternarPagina={props.onAlternarPagina ?? vi.fn()}
        onComparar={vi.fn()}
        onExportar={vi.fn()}
        onSeguir={vi.fn()}
        onLimpiar={vi.fn()}
      />
    </TooltipProvider>,
  );
}

afterEach(cleanup);

describe("DetalleSeleccion", () => {
  it("no se pinta sin filas marcadas", () => {
    pintar({ seleccionadas: 0 });
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("ofrece seleccionar toda la página, solo por debajo de md", () => {
    const onAlternarPagina = vi.fn();
    pintar({ seleccionadas: 2, onAlternarPagina });
    const casilla = screen.getByRole("checkbox", { name: "Seleccionar todas las filas de la página" });
    expect(casilla).toHaveAttribute("aria-checked", "false");
    // En escritorio la da la cabecera de la tabla: aquí sería un duplicado.
    expect(casilla).toHaveClass("md:hidden");
    // Diana de 44 px con el dedo (DESIGN.md, «Dianas táctiles»).
    expect(casilla).toHaveClass("diana-tactil");
    fireEvent.click(casilla);
    expect(onAlternarPagina).toHaveBeenCalledOnce();
  });

  it("marca la casilla cuando toda la página está seleccionada", () => {
    pintar({ seleccionadas: 25, todasLaPagina: true });
    expect(screen.getByRole("checkbox", { name: "Seleccionar todas las filas de la página" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });
});
