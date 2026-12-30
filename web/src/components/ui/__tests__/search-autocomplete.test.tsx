import type { ComponentProps } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { SearchAutocomplete } from "@/components/ui/search-autocomplete";

const onChange = vi.fn();
const onSubmit = vi.fn();

/** Monta el buscador, le da el foco y devuelve su campo. */
function enfocar(value: string, props: Partial<ComponentProps<typeof SearchAutocomplete>> = {}) {
  render(<SearchAutocomplete value={value} onChange={onChange} onSubmit={onSubmit} {...props} />);
  const campo = screen.getByRole("combobox");
  expect(campo).toHaveAttribute("aria-expanded", "false");
  fireEvent.focus(campo);
  return campo;
}
const tecla = (campo: HTMLElement, key: string) => fireEvent.keyDown(campo, { key });
const activa = () => screen.getByRole("combobox").getAttribute("aria-activedescendant");
const opciones = () => screen.queryAllByRole("option").map((opcion) => opcion.textContent);

beforeEach(() => vi.clearAllMocks());

describe("SearchAutocomplete", () => {
  it.each<[string, string, Partial<ComponentProps<typeof SearchAutocomplete>>, string[]]>([
    ["sin nada que sugerir no abre la lista", "", { suggestions: [] }, []],
    ["vacío ofrece las búsquedas recientes", "", { recentSearches: ["anterior búsqueda"] }, ["anterior búsqueda"]],
    [
      "filtra las que contienen lo escrito",
      "con",
      { suggestions: ["contrato", "consulta", "obra"] },
      ["contrato", "consulta"],
    ],
    [
      "no sugiere lo que ya está escrito entero",
      "contrato",
      { suggestions: ["contrato", "contratos públicos"] },
      ["contratos públicos"],
    ],
  ])("%s", (_caso, value, props, esperadas) => {
    const campo = enfocar(value, props);
    expect(opciones()).toEqual(esperadas);
    expect(screen.queryAllByRole("listbox")).toHaveLength(esperadas.length ? 1 : 0);
    expect(campo).toHaveAttribute("aria-expanded", String(esperadas.length > 0));
  });

  it("las flechas recorren las opciones sin dar la vuelta, y vuelven al campo", () => {
    const campo = enfocar("con", { suggestions: ["contrato", "consulta"] });
    expect(activa()).toBeNull();
    tecla(campo, "ArrowDown");
    expect(activa()).toMatch(/-0$/);
    tecla(campo, "ArrowDown");
    expect(activa()).toMatch(/-1$/);
    tecla(campo, "ArrowDown");
    expect(activa()).toMatch(/-1$/);
    tecla(campo, "ArrowUp");
    tecla(campo, "ArrowUp");
    expect(activa()).toBeNull();
  });

  it.each<[string, (campo: HTMLElement) => void]>([
    [
      "Intro sobre la activa",
      (campo) => {
        tecla(campo, "ArrowDown");
        tecla(campo, "Enter");
      },
    ],
    ["pulsarla", () => fireEvent.mouseDown(screen.getAllByRole("option")[0])],
  ])("%s elige la opción y busca", (_caso, elegir) => {
    elegir(enfocar("con", { suggestions: ["contrato", "consulta"] }));
    expect(onChange).toHaveBeenCalledWith("contrato");
    expect(onSubmit).toHaveBeenCalledWith("contrato");
  });

  it("Enter with no active item calls onSubmit with current value", () => {
    tecla(enfocar("query"), "Enter");
    expect(onSubmit).toHaveBeenCalledWith("query");
  });

  it("Escape closes the listbox", () => {
    const campo = enfocar("con", { suggestions: ["contrato"] });
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    tecla(campo, "Escape");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("se cierra al salir del campo con Tab, sin elegir nada", () => {
    const campo = enfocar("con", { suggestions: ["contrato"] });
    tecla(campo, "ArrowDown");
    tecla(campo, "Tab");
    fireEvent.blur(campo);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(activa()).toBeNull();
    expect(onChange).not.toHaveBeenCalled();
  });
});
