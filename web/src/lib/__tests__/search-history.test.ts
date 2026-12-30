import { describe, it, expect, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useSearchHistory } from "@/lib/search-history";

const KEY = "licsap_search_history";

/** El historial que queda tras buscar esos términos, en orden. */
function buscar(...terminos: string[]): string[] {
  const { result } = renderHook(() => useSearchHistory());
  for (const termino of terminos) act(() => result.current.addToHistory(termino));
  return result.current.history;
}

describe("useSearchHistory", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it.each([
    ["empieza vacío", [], []],
    ["un término repetido vuelve al principio", ["contrato", "licitacion", "contrato"], ["contrato", "licitacion"]],
    ["ignora los de menos de dos caracteres", ["", "a", "ok"], ["ok"]],
    ["recorta los espacios", ["  espaciado  "], ["espaciado"]],
  ])("%s", (_caso, terminos, esperado) => {
    expect(buscar(...terminos)).toEqual(esperado);
  });

  it("guarda diez, los últimos", () => {
    const terminos = Array.from({ length: 12 }, (_, i) => `term-${i + 1}`);
    expect(buscar(...terminos)).toEqual(terminos.slice(2).reverse());
  });

  it("lee lo guardado al montar, pone lo nuevo delante y lo persiste", () => {
    localStorage.setItem(KEY, JSON.stringify(["viejo"]));
    expect(buscar()).toEqual(["viejo"]);
    expect(buscar("nuevo")).toEqual(["nuevo", "viejo"]);
    expect(JSON.parse(localStorage.getItem(KEY)!)).toEqual(["nuevo", "viejo"]);
  });
});
