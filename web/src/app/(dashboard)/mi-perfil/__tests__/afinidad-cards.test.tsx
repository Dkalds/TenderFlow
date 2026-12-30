import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { CpvsInteresCard, nombreDeCpv, sugerirCpvs } from "../_components/afinidad-cards";

/**
 * Un CPV son ocho dígitos que nadie se sabe: la tarjeta los nombra con el
 * catálogo de la API, y un código que el catálogo no conoce sigue siendo válido.
 */

const CATALOGO = [
  { codigo: "48000000", nombre: "Software y sistemas información" },
  { codigo: "72000000", nombre: "Servicios TI: consultoría, desarrollo, internet" },
  { codigo: "72260000", nombre: "Servicios relacionados con software" },
  { codigo: "72267000", nombre: "Mantenimiento y reparación de software" },
];

it.each([
  ["el código exacto", "72260000", CATALOGO, "Servicios relacionados con software"],
  ["uno parcial, por el nivel que lo contiene", "7226", CATALOGO, "Servicios relacionados con software"],
  ["uno más fino, por el nivel que lo contiene", "72262000", CATALOGO, "Servicios relacionados con software"],
  ["uno más fino, por la división", "72999999", CATALOGO, "Servicios TI: consultoría, desarrollo, internet"],
  ["lo que el catálogo no conoce se queda sin nombre", "45000000", CATALOGO, null],
  ["sin catálogo no hay nombres", "72000000", [], null],
])("nombreDeCpv: %s", (_caso, codigo, catalogo, nombre) => {
  expect(nombreDeCpv(codigo, catalogo)).toBe(nombre);
});

it.each([
  ["por el principio del código", "7226", [], ["72260000", "72267000"]],
  ["por el nombre, sin importar tildes ni mayúsculas", "CONSULTORIA", [], ["72000000"]],
  ["sin lo que ya está elegido", "7226", ["72260000"], ["72267000"]],
  ["nada con el campo vacío", "  ", [], []],
])("sugerirCpvs: %s", (_caso, texto, elegidos, sugeridos) => {
  expect(sugerirCpvs(texto, CATALOGO, elegidos).map((s) => s.codigo)).toEqual(sugeridos);
});

function renderCard(sobrescribe: Partial<React.ComponentProps<typeof CpvsInteresCard>> = {}) {
  const props = {
    cpvs: [],
    cpvInput: "",
    onCpvInputChange: vi.fn(),
    onAdd: vi.fn(),
    onRemove: vi.fn(),
    catalogo: CATALOGO,
    ...sobrescribe,
  };
  render(<CpvsInteresCard {...props} />);
  return props;
}

describe("CpvsInteresCard", () => {
  it("al escribir parte del nombre ofrece el código, y pulsarlo lo añade", () => {
    const { onAdd } = renderCard({ cpvInput: "mantenimiento" });

    fireEvent.click(screen.getByRole("button", { name: "Añadir 72267000, Mantenimiento y reparación de software" }));

    expect(onAdd).toHaveBeenCalledWith("72267000");
    // Un nombre no es un código: no se regaña mientras haya algo que elegir.
    expect(screen.queryByText(/Ningún CPV con nombre coincide/)).not.toBeInTheDocument();
  });

  it("los chips llevan el nombre junto al código", () => {
    const { onRemove } = renderCard({ cpvs: ["72000000", "45000000"] });

    expect(
      screen.getByRole("button", { name: "Quitar 72000000, Servicios TI: consultoría, desarrollo, internet" }),
    ).toHaveTextContent("72000000");
    // El que el catálogo no conoce sigue ahí, solo con su código.
    fireEvent.click(screen.getByRole("button", { name: "Quitar 45000000" }));
    expect(onRemove).toHaveBeenCalledWith("45000000");
  });

  it("un código válido que no está en el catálogo se puede añadir igual", () => {
    const { onAdd } = renderCard({ cpvInput: "45000000" });

    fireEvent.click(screen.getByRole("button", { name: "Añadir" }));
    expect(onAdd).toHaveBeenCalledWith();
  });

  it("lo que ni es un código ni coincide con ningún nombre se explica", () => {
    renderCard({ cpvInput: "zzz" });

    expect(screen.getByText(/Ningún CPV con nombre coincide/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Añadir" })).toBeDisabled();
  });

  it("sin catálogo quedan los códigos a secas", () => {
    renderCard({ catalogo: [], cpvs: ["72000000"], cpvInput: "7226" });

    expect(screen.getByRole("button", { name: "Quitar 72000000" })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "CPV que coinciden" })).not.toBeInTheDocument();
  });
});
