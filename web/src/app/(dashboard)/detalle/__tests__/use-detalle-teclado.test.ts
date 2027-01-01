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
