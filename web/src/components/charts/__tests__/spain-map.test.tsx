import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { SpainMap } from "@/components/charts/spain-map";
import { clasesPorCuantil, nombreEnMapa } from "@/components/charts/mapa-espana";

const DATA = [
  { ccaa: "Comunidad de Madrid", value: 1_500_000_000 },
  { ccaa: "Cataluña", value: 2_000_000 },
  { ccaa: "Galicia", value: 3_500 },
];

describe("SpainMap", () => {
  it("cuando filtra, cada comunidad es un botón que manda el nombre que trajo el dato", () => {
    // El mapa la llama «Madrid» y la columna «Comunidad de Madrid»: mandar la
    // del mapa dejaba el ámbito en una comunidad que no casa con ninguna fila.
    const onCcaaClick = vi.fn();
    render(<SpainMap data={DATA} metric="Licitaciones" onCcaaClick={onCcaaClick} />);
    expect(
      screen.getByRole("region", { name: "Mapa de España por comunidad autónoma: Licitaciones" }),
    ).toHaveAccessibleDescription(/Tabulador/);

    const madrid = screen.getByRole("button", { name: /^Madrid: Licitaciones .*Filtrar por esta comunidad$/ });
    fireEvent.click(madrid);
    fireEvent.keyDown(madrid, { key: "Enter" });
    expect(onCcaaClick.mock.calls).toEqual([["Comunidad de Madrid"], ["Comunidad de Madrid"]]);
  });

  it("dibuja las diecisiete comunidades y las dos ciudades, con o sin dato", () => {
    render(<SpainMap data={DATA} onCcaaClick={vi.fn()} />);
    expect(screen.getAllByRole("button")).toHaveLength(19);
    expect(screen.getByRole("button", { name: /^Cataluña: Valor 2\.000\.000/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Murcia: Valor sin datos/ })).toBeInTheDocument();
  });

  it("suma dos grafías de la misma comunidad en vez de quedarse con la última", () => {
    const data = ["Cataluña", "Catalunya"].map((ccaa, i) => ({ ccaa, value: 10 - 5 * i }));
    render(<SpainMap data={data} onCcaaClick={vi.fn()} />);
    expect(screen.getByRole("button", { name: /^Cataluña: Valor 15\b/ })).toBeInTheDocument();
  });

  it("marca las comunidades del ámbito", () => {
    render(<SpainMap data={DATA} activas={new Set(["Galicia"])} onCcaaClick={vi.fn()} />);
    expect(screen.getByRole("button", { name: /^Galicia/ })).toHaveAttribute("aria-pressed", "true");
    const fuera = screen.getByRole("button", { name: /^Cataluña/ });
    expect(fuera).toHaveAttribute("aria-pressed", "false");
    // Se apaga el dibujo, no la cifra.
    expect(fuera.getAttribute("class")).toContain("[&_path]:opacity-35");
    expect(fuera.getAttribute("class")).not.toMatch(/(^|\s)opacity-35/);
  });

  it("rodea las elegidas y la enfocada, también las ciudades autónomas, que son círculos", () => {
    const { container } = render(
      <SpainMap data={DATA} activas={new Set(["Galicia", "Ceuta"])} onCcaaClick={vi.fn()} />,
    );
    const grosores = () =>
      [...container.querySelectorAll("g.stroke-foreground > *")].map(
        (c) => `${c.tagName} ${c.getAttribute("stroke-width")}`,
      );
    expect(grosores()).toEqual(["path 3", "circle 3"]);
    fireEvent.focus(screen.getByRole("button", { name: /^Melilla/ }));
    expect(grosores()).toEqual(["path 3", "circle 3", "circle 5"]);
  });

  it("al enfocar una comunidad enseña su cifra entera", () => {
    render(<SpainMap data={DATA} metric="Importe" onCcaaClick={vi.fn()} />);
    fireEvent.focus(screen.getByRole("button", { name: /^Galicia/ }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Importe: 3500");
  });

  it("sin acción de filtrar, las comunidades no se vuelven botones", () => {
    render(<SpainMap data={DATA} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("clasesPorCuantil", () => {
  it("reparte por posición: un valor enorme no aplasta al resto", () => {
    const clase = clasesPorCuantil([1, 2, 3, 1_000_000]);
    expect([1, 2, 3, 1_000_000].map(clase)).toEqual([1, 2, 3, 4]);
  });

  it("el cero o la ausencia quedan fuera", () => {
    const clase = clasesPorCuantil([0, 5, 5, 5, 9]);
    expect(clase(0)).toBe(0);
    expect(clase(undefined)).toBe(0);
  });
});

it("nombreEnMapa reconoce las grafías oficiales y deja pasar lo que no conoce", () => {
  expect(nombreEnMapa("Illes Balears")).toBe("Islas Baleares");
  expect(nombreEnMapa("cataluña")).toBe("Cataluña");
  expect(nombreEnMapa("Portugal")).toBe("Portugal");
});
