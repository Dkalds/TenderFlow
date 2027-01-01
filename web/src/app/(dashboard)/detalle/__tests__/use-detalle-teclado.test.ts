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

it("con una ficha al lado, J y K abren la siguiente y la anterior a partir de ella, no del cursor", () => {
  const mergedRows = ["A", "B", "C"].map((id_externo) => ({ id_externo }));
  const openDetail = vi.fn();
  const fijos = { closeComparator: vi.fn(), closeDetail: vi.fn(), openDetail, toggleFavorite: vi.fn() };
  const { rerender } = renderHook(
    (detailId: string | null) => useDetalleTeclado({ mergedRows, detailId, showComparator: false, ...fijos }),
    { initialProps: "B" as string | null },
  );
  fireEvent.keyDown(document.body, { key: "j" });
  rerender("C");
  // En la última no hay siguiente: no vuelve a abrir la misma.
  fireEvent.keyDown(document.body, { key: "j" });
  fireEvent.keyDown(document.body, { key: "k" });
  expect(openDetail.mock.calls).toEqual([["C"], ["B"]]);

  // Sin ficha, solo mueven el cursor.
  rerender(null);
  fireEvent.keyDown(document.body, { key: "k" });
  expect(openDetail).toHaveBeenCalledTimes(2);
});

it("al volver de la ficha completa solo acerca la fila si se pasó a otra, sin meterla bajo los rótulos", () => {
  const tabla = `<table><thead><tr></tr><tr></tr></thead><tbody><tr data-detalle-row="cursor"></tr></tbody></table>`;
  const acercar = vi.spyOn(Element.prototype, "scrollIntoView");
  const fijos = { closeComparator: vi.fn(), closeDetail: vi.fn(), openDetail: vi.fn(), toggleFavorite: vi.fn() };
  const mergedRows = [{ id_externo: "A" }, { id_externo: "B" }];
  const { rerender } = renderHook(
    (fichaCompleta: boolean) =>
      useDetalleTeclado({ mergedRows, detailId: "A", showComparator: false, ...fijos, fichaCompleta }),
    { initialProps: true },
  );
  const volver = () => {
    document.body.innerHTML = tabla;
    // jsdom no mide. La segunda fila de la cabecera, la de los repartos, no se queda pegada.
    vi.spyOn(document.querySelector("thead tr") as HTMLElement, "offsetHeight", "get").mockReturnValue(36);
    rerender(false);
  };
  volver();
  expect(acercar).not.toHaveBeenCalled();

  document.body.innerHTML = "";
  rerender(true);
  fireEvent.keyDown(document.body, { key: "j" });
  volver();
  const fila = document.querySelector<HTMLElement>("tbody tr")!;
  expect(acercar.mock.contexts).toEqual([fila]);
  expect(fila.style.scrollMarginTop).toBe("36px");
});
