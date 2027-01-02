/** Qué se mueve al cambiar una lista, y cuándo no: con el teclado, al arrastrar, al filtrar o con movimiento reducido. */
import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { filaQueSeCierra, tarjetaQueViaja } from "@/lib/movimiento";

const ALTO = 40;
const animar = vi.fn();

beforeEach(() => {
  animar.mockClear();
  Element.prototype.animate = function (this: Element, ...args) {
    animar(this.id, ...args);
    return {} as Animation;
  };
  // jsdom no maqueta: cada nodo mide 40 y va debajo de sus hermanos; cada columna, a 300 de la otra.
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const top = [...(this.parentElement?.children ?? [])].indexOf(this) * ALTO;
    const left = Number(this.parentElement?.dataset.x ?? 0);
    return { top, left, x: left, y: top, height: ALTO, width: 100 } as DOMRect;
  });
  fireEvent.pointerDown(document.body);
});
afterEach(() => {
  vi.restoreAllMocks();
  Reflect.deleteProperty(Element.prototype, "animate");
});

describe("filaQueSeCierra", () => {
  const lista = (ids: string[]) => (
    <ul>
      {ids.map((id) => (
        <li key={id} id={id} ref={filaQueSeCierra} />
      ))}
    </ul>
  );
  const quitar = async (antes: string[], despues: string[]) => {
    const { rerender } = render(lista(antes));
    await act(async () => rerender(lista(despues)));
  };

  it("la de debajo sube desde donde estaba hasta el sitio de la que se fue", async () => {
    await quitar(["a", "b", "c"], ["a", "c"]);
    expect(animar).toHaveBeenCalledOnce();
    expect(animar).toHaveBeenCalledWith("c", [{ marginTop: `${ALTO}px`, offset: 0 }], {
      duration: 150,
      easing: "ease",
    });
  });

  it.each([
    ["es la última", () => undefined, ["a", "b"], ["a"]],
    ["se van varias a la vez", () => undefined, ["a", "b", "c", "d"], ["a", "d"]],
    ["se descarta con el teclado", () => fireEvent.keyDown(document.body, { key: "x" }), ["a", "b"], ["b"]],
    [
      "se pide menos movimiento",
      () => vi.spyOn(window, "matchMedia").mockReturnValue({ matches: true } as MediaQueryList),
      ["a", "b"],
      ["b"],
    ],
  ])("no se mueve nada si %s", async (_caso, antesDe, antes, despues) => {
    antesDe();
    await quitar(antes, despues);
    expect(animar).not.toHaveBeenCalled();
  });
});

describe("tarjetaQueViaja", () => {
  const tablero = (estado: string, columna: string) => (
    <>
      {["0", "300"].map((x) => (
        <div key={x} data-x={x}>
          {x === columna && <article id="oportunidad-1" data-estado={estado} ref={tarjetaQueViaja} />}
        </div>
      ))}
    </>
  );
  const mover = async (estado: string, columna: string) => {
    const { rerender } = render(tablero("identified", "0"));
    await act(async () => rerender(tablero(estado, columna)));
  };

  it("al cambiar de estado va a su columna desde la que tenía", async () => {
    await mover("qualifying", "300");
    expect(animar).toHaveBeenCalledOnce();
    const [id, [desde, hasta]] = animar.mock.calls[0];
    expect([id, desde.translate, hasta.translate]).toEqual(["oportunidad-1", "-300px 0px", "0px 0px"]);
  });

  it("si solo cambia de sitio, o llega arrastrada, aparece en él", async () => {
    await mover("identified", "300");
    fireEvent.dragStart(document.body);
    await mover("qualifying", "300");
    expect(animar).not.toHaveBeenCalled();
  });
});
