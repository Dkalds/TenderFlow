/** Los cuatro estados del cuerpo de la tabla de Detalle, uno solo a la vez: cargando, error, vacía y filas. */
import { describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { MergedRow } from "../_hooks/detalle-table-model";

// La fila tiene su propio test: aquí solo importa cuántas se pintan y si van atenuadas.
vi.mock("../_components/detalle-fila", () => ({
  DetalleFila: ({ row, atenuada }: { row: MergedRow; atenuada: boolean }) => (
    <tr data-testid="fila" data-atenuada={String(atenuada)}>
      <td>{row.id_externo}</td>
    </tr>
  ),
}));

import { DetalleTabla, estadoDeTabla, type EstadoTabla } from "../_components/detalle-tabla";

const FILAS = [{ id_externo: "a" }, { id_externo: "b" }] as unknown as MergedRow[];

function pintar(estado: EstadoTabla) {
  const handlers = { onRetry: vi.fn(), onLimpiar: vi.fn() };
  const { container } = render(
    <DetalleTabla
      rows={estado.tipo === "filas" ? FILAS : []}
      sorting={[]}
      allPageSelected={false}
      onToggleAllPage={() => {}}
      onToggleSort={() => {}}
      estado={estado}
      detailId={null}
      cursor={0}
      rowSelection={{}}
      ccaas={[]}
      tecnologias={[]}
      compact={false}
      onOpen={() => {}}
      onToggleSelect={() => {}}
      onToggleCcaa={() => {}}
      onToggleTecnologia={() => {}}
      {...handlers}
    />,
  );
  return { container, ...handlers };
}

describe("estadoDeTabla", () => {
  const error = new Error("caída");

  it.each([
    ["la primera carga gana a todo lo demás", { isLoading: true, error, hayFilas: false }, { tipo: "cargando" }],
    ["un fallo no se confunde con «sin resultados»", { error, hayFilas: false }, { tipo: "error", error }],
    ["sin filas, vacía y con su recorte", { hayFilas: false, conRecorte: true }, { tipo: "vacia", conRecorte: true }],
    ["con filas y pidiendo, refresca", { isFetching: true }, { tipo: "filas", refrescando: true }],
    ["con filas y en reposo, no", {}, { tipo: "filas", refrescando: false }],
  ])("%s", (_, cambios, estado) => {
    const base = { isLoading: false, isFetching: false, error: null, hayFilas: true, conRecorte: false };
    expect(estadoDeTabla({ ...base, ...cambios })).toEqual(estado);
  });
});

describe("DetalleTabla", () => {
  it("cargando: esqueleto, sin filas, sin alerta y sin vacío", () => {
    const { container } = pintar({ tipo: "cargando" });
    expect(container.querySelectorAll("tbody tr")).toHaveLength(12);
    expect(screen.queryByTestId("fila")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("Sin resultados")).toBeNull();
  });

  it("error: alerta fuera de la tabla con reintento, y la cabecera sigue", () => {
    const { onRetry } = pintar({ tipo: "error", error: new Error("caída") });
    expect(screen.getByRole("alert").closest("table")).toBeNull();
    expect(screen.getByText("No se pudo cargar la tabla")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Seleccionar todas las filas de la página" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(onRetry).toHaveBeenCalledOnce();
    expect(screen.queryByTestId("fila")).toBeNull();
  });

  it.each([
    ["sin recorte: limpia solo el ámbito", false, "el ámbito actual.", "Limpiar ámbito"],
    [
      "con recorte: lo dice y limpia los dos",
      true,
      "el ámbito actual ni con el recorte por fecha de cierre.",
      "Limpiar ámbito y recorte",
    ],
  ])("vacía %s", (_, conRecorte, motivo, boton) => {
    const { onLimpiar } = pintar({ tipo: "vacia", conRecorte });
    expect(screen.getByText(`Ninguna licitación encaja con ${motivo}`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: boton }));
    expect(onLimpiar).toHaveBeenCalledOnce();
  });

  it("filas: una por fila, atenuadas solo mientras refresca", () => {
    for (const refrescando of [false, true]) {
      cleanup();
      pintar({ tipo: "filas", refrescando });
      const atenuadas = screen.getAllByTestId("fila").map((fila) => fila.dataset.atenuada);
      expect(atenuadas).toEqual([String(refrescando), String(refrescando)]);
    }
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("Sin resultados")).toBeNull();
  });
});
