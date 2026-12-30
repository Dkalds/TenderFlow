import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { DataTable } from "@/components/ui/data-table";
import { IndicadorOrden } from "@/components/ui/indicador-orden";

const DATOS = [
  { name: "Beta", value: 2 },
  { name: "Alpha", value: 1 },
];

function montar(data = DATOS) {
  const columns = [
    { accessorKey: "name", header: "Nombre" },
    { accessorKey: "value", header: "Valor" },
  ];
  render(<DataTable columns={columns} data={data} emptyMessage="Nada aquí" />);
  return (columna: string) => screen.getByRole("columnheader", { name: columna });
}

describe("DataTable", () => {
  it("pinta cada fila y ordena al pulsar la cabecera; el orden lo anuncia aria-sort, no el icono", () => {
    const cabecera = montar();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    const nombre = cabecera("Nombre");
    expect(nombre).toHaveAttribute("aria-sort", "none");
    expect(nombre).toHaveClass("group");
    expect(nombre.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    fireEvent.click(nombre);
    expect(nombre).toHaveAttribute("aria-sort", "ascending");
    fireEvent.click(nombre);
    expect(nombre).toHaveAttribute("aria-sort", "descending");
  });

  it("ordena también con Intro; una columna numérica empieza por el mayor", () => {
    const valor = montar()("Valor");
    expect(valor).toHaveAttribute("aria-sort", "none");
    fireEvent.keyDown(valor, { key: "Enter" });
    expect(valor).toHaveAttribute("aria-sort", "descending");
  });

  it("shows the empty message when there is no data", () => {
    montar([]);
    expect(screen.getByText("Nada aquí")).toBeInTheDocument();
  });
});

describe("IndicadorOrden", () => {
  it.each(["asc", "desc"] as const)("la columna activa (%s) enseña su sentido, en el color del texto", (direccion) => {
    const { container } = render(<IndicadorOrden direccion={direccion} />);
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector("svg")).toHaveClass("text-foreground", "h-3", "w-3");
  });

  it("en reposo no se ve con ratón, aparece al pasar o enfocar y se queda tenue en táctil", () => {
    const { container } = render(<IndicadorOrden direccion={false} />);
    expect(container.querySelector("svg")).toHaveClass(
      "opacity-0",
      "group-hover:opacity-60",
      "group-focus-visible:opacity-60",
      "pointer-coarse:opacity-40",
    );
  });
});
