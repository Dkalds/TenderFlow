import { fireEvent, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useDetalleTeclado } from "../_hooks/use-detalle-teclado";

it("la S usa siempre el último «seguir»: dos seguidas siguen y dejan de seguir, no siguen dos veces", () => {
  const filas = [{ id_externo: "A" }];
  const fijos = { closeComparator: vi.fn(), closeDetail: vi.fn(), openDetail: vi.fn() };
  const [primera, segunda] = [vi.fn(), vi.fn()];
  const { rerender } = renderHook(
    (toggleFavorite: (id: string) => void) =>
      useDetalleTeclado({ mergedRows: filas, detailId: null, showComparator: false, ...fijos, toggleFavorite }),
    { initialProps: primera },
  );
  fireEvent.keyDown(document.body, { key: "s" });
  rerender(segunda);
  fireEvent.keyDown(document.body, { key: "s" });
  expect(primera).toHaveBeenCalledTimes(1);
  expect(segunda).toHaveBeenCalledExactlyOnceWith("A");
});

it("al volver de la ficha completa acerca la fila por la que se iba, sin meterla bajo la cabecera", () => {
  document.body.innerHTML = `<table><thead></thead><tbody><tr data-detalle-row="cursor"></tr></tbody></table>`;
  // jsdom no mide.
  vi.spyOn(document.querySelector("thead")!, "offsetHeight", "get").mockReturnValue(146);
  const acercar = vi.spyOn(Element.prototype, "scrollIntoView");
  const fijos = { closeComparator: vi.fn(), closeDetail: vi.fn(), openDetail: vi.fn(), toggleFavorite: vi.fn() };
  const { rerender } = renderHook(
    (fichaCompleta: boolean) =>
      useDetalleTeclado({ mergedRows: [], detailId: "A", showComparator: false, ...fijos, fichaCompleta }),
    { initialProps: true },
  );
  acercar.mockClear();
  rerender(false);
  const fila = document.querySelector("tr")!;
  expect(acercar.mock.contexts).toEqual([fila]);
  expect(fila.style.scrollMarginTop).toBe("146px");
});
