import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import {
  Table,
  TableHeader,
  TableBody,
  TableHead,
  TableRow,
  TableCell,
  TableCaption,
  CABECERA_COLUMNA,
} from "@/components/ui/table";

describe("Table", () => {
  it("es una tabla con su título, cabeceras y filas, y respeta clase y ref del llamador", () => {
    const ref = { current: null as HTMLTableElement | null };
    render(
      <Table ref={ref} className="tabla-propia">
        <TableCaption>Listado de licitaciones</TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead>Nombre</TableHead>
            <TableHead>Importe</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow className="fila-propia">
            <TableCell>Proyecto A</TableCell>
            <TableCell numeric>10.000 €</TableCell>
          </TableRow>
        </TableBody>
      </Table>,
    );
    expect(screen.getByRole("table", { name: "Listado de licitaciones" })).toBe(ref.current);
    expect(ref.current).toHaveClass("tabla-propia");
    // La tabla se desplaza dentro de su contenedor, no en la página.
    expect(ref.current?.parentElement).toHaveClass("overflow-auto");
    expect(screen.getAllByRole("rowgroup").map((grupo) => grupo.tagName)).toEqual(["THEAD", "TBODY"]);
    expect(screen.getByRole("row", { name: "Proyecto A 10.000 €" })).toHaveClass("fila-propia");
    // La columna de cifras va a la derecha, sin pasar la prop al DOM.
    const cifra = screen.getByRole("cell", { name: "10.000 €" });
    expect(cifra).toHaveClass("text-right");
    expect(cifra).not.toHaveAttribute("numeric");

    const cabecera = screen.getByRole("columnheader", { name: "Nombre" });
    expect(cabecera).toHaveClass(...CABECERA_COLUMNA.split(" "));
    expect(cabecera.className).not.toMatch(/font-mono|text-\[/);
  });

  it("la cabecera de columna es la única versal: sans, 11 px y un tracking corto", () => {
    expect(CABECERA_COLUMNA).toContain("uppercase");
    expect(CABECERA_COLUMNA).toContain("text-tf-micro");
    expect(CABECERA_COLUMNA).not.toContain("font-mono");
  });
});
