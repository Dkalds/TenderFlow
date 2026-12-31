import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MultiSelect } from "@/components/ui/multi-select";

const onChange = vi.fn();

/** Monta el control con lo elegido y devuelve su disparador. */
function montar(selected: string[] = [], props: Partial<ComponentProps<typeof MultiSelect>> = {}) {
  render(
    <MultiSelect
      aria-label="Comunidad autónoma"
      options={["Andalucía", "Cataluña", "Comunidad de Madrid", "País Vasco"]}
      selected={selected}
      onChange={onChange}
      placeholder="Añadir CCAA…"
      {...props}
    />,
  );
  return screen.getByRole("button", { name: /^Comunidad autónoma: / });
}
const opcion = (name: string) => screen.queryByRole("option", { name });

describe("MultiSelect", () => {
  it.each([
    ["el placeholder sin selección", [], "Añadir CCAA…"],
    ["cuántas hay seleccionadas", ["Cataluña", "País Vasco"], "2 seleccionadas"],
  ])("el disparador enseña %s, y lo dice en su nombre", (_caso, selected, texto) => {
    const disparador = montar(selected);
    expect(disparador).toHaveTextContent(texto);
    expect(disparador).toHaveAccessibleName(`Comunidad autónoma: ${texto}`);
  });

  it.each([
    ["marcar una opción la añade a la selección", ["Cataluña"], "País Vasco", ["Cataluña", "País Vasco"], false],
    ["desmarcarla la quita desde el propio control", ["Cataluña", "País Vasco"], "Cataluña", ["País Vasco"], false],
    ["en modo single, elegir reemplaza en vez de acumular", ["Cataluña"], "País Vasco", ["País Vasco"], true],
  ])("%s", (_caso, selected, elegida, resultado, single) => {
    fireEvent.click(montar(selected, { single }));
    expect(screen.getByRole("listbox")).toHaveAttribute("aria-multiselectable", String(!single));
    fireEvent.click(opcion(elegida)!);
    expect(onChange).toHaveBeenLastCalledWith(resultado);
  });

  it("la búsqueda ignora tildes, e informa cuando no encuentra nada", () => {
    fireEvent.click(montar());
    const buscador = screen.getByLabelText("Buscar en Comunidad autónoma");
    fireEvent.change(buscador, { target: { value: "andalucia" } });
    expect(opcion("Andalucía")).toBeInTheDocument();
    expect(opcion("Cataluña")).not.toBeInTheDocument();
    fireEvent.change(buscador, { target: { value: "zzz" } });
    expect(screen.getByText("Sin coincidencias")).toBeInTheDocument();
  });
});
