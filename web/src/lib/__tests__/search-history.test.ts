import { describe, it, expect, beforeEach, vi } from "vitest";
import { renderHook, act } from "@testing-library/react";

const sesion = vi.hoisted((): { user: { user_id?: number | null } | null } => ({ user: null }));
vi.mock("@/lib/auth", () => ({ useSession: () => sesion }));

import { useSearchHistory } from "@/lib/search-history";

/** El historial que queda tras buscar esos términos, en orden. */
function buscar(...terminos: string[]): string[] {
  const { result } = renderHook(() => useSearchHistory());
  for (const termino of terminos) act(() => result.current.addToHistory(termino));
  return result.current.history;
}

describe("useSearchHistory", () => {
  beforeEach(() => {
    localStorage.clear();
    sesion.user = { user_id: 1 };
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
    buscar("viejo");
    expect(buscar()).toEqual(["viejo"]);
    expect(buscar("nuevo")).toEqual(["nuevo", "viejo"]);
    expect(buscar()).toEqual(["nuevo", "viejo"]);
  });

  it("cada cuenta ve solo lo suyo en un navegador compartido", () => {
    buscar("de la primera");
    sesion.user = { user_id: 2 };
    expect(buscar()).toEqual([]);
    expect(buscar("de la segunda")).toEqual(["de la segunda"]);
    sesion.user = { user_id: 1 };
    expect(buscar()).toEqual(["de la primera"]);
  });

  it("relee cuando se conoce la sesión y cuando cambia de cuenta, sin desmontar", () => {
    buscar("de la primera");
    sesion.user = null;
    const { result, rerender } = renderHook(() => useSearchHistory());
    expect(result.current.history).toEqual([]);
    sesion.user = { user_id: 1 };
    rerender();
    expect(result.current.history).toEqual(["de la primera"]);
    act(() => result.current.addToHistory("otra"));
    sesion.user = { user_id: 2 };
    rerender();
    expect(result.current.history).toEqual([]);
  });

  it("sin sesión no guarda nada", () => {
    sesion.user = null;
    expect(buscar("de nadie")).toEqual([]);
    expect(localStorage).toHaveLength(0);
  });

  it("la lista que no decía de quién era se borra sin dársela a nadie", () => {
    localStorage.setItem("licsap_search_history", JSON.stringify(["de otra persona"]));
    expect(buscar()).toEqual([]);
    expect(localStorage.getItem("licsap_search_history")).toBeNull();
  });
});
