/**
 * Lo que el mapa sabe de su sitio: cuánto mide, qué dibujo le toca y qué lo tapa.
 *
 * jsdom no mide ni carga la hoja de estilos: aquí las cajas y el fondo se ponen a mano.
 */
import { act, cleanup, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useMedidas } from "../use-medidas";

/** Los observadores que siguen puestos, con lo que mira cada uno. */
const observadores = new Map<() => void, Element[]>();
const mirados = () => [...observadores.values()].map((elementos) => elementos.map(({ id }) => id));
const avisar = () => act(() => observadores.forEach((_elementos, medir) => medir()));

/** Lo que mide cada elemento, por su `id`; lo que no está mide cero. */
let cajas: Record<string, DOMRect>;

const TUMBADO = new DOMRect(100, 50, 1000, 600);
const DE_PIE = new DOMRect(0, 40, 390, 800);
/** A 28 px de la derecha y del fondo del mapa tumbado, que es donde se ancla. */
const fichaDe = (alto: number) => new DOMRect(700, 622 - alto, 372, alto);

beforeEach(() => {
  observadores.clear();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private readonly medir: () => void) {
        observadores.set(medir, []);
      }
      observe(elemento: Element) {
        observadores.get(this.medir)!.push(elemento);
      }
      disconnect() {
        observadores.delete(this.medir);
      }
    },
  );
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    return cajas[this.id] ?? new DOMRect();
  });
});

function montar(dibujo: "ancha" | "alta", medidas: Record<string, DOMRect>) {
  cajas = medidas;
  document.body.innerHTML = `
    <div data-carta>
      <div id="lienzo"></div>
      <div id="barra" data-ocupa></div>
      <div id="ficha" data-ocupa="ficha"></div>
      <div id="adorno"></div>
    </div>`;
  const lienzo = { current: document.getElementById("lienzo")! };
  lienzo.current.style.backgroundImage = `url("/costa/${dibujo}.svg")`;
  return renderHook((clave: string) => useMedidas(lienzo, clave), { initialProps: "una" });
}

describe("el dibujo", () => {
  it.each([
    ["tumbado", "ancha", TUMBADO, { ancho: 1000, alto: 600, ancha: true, ocupado: [] }],
    ["de pie", "alta", DE_PIE, { ancho: 390, alto: 800, ancha: false, ocupado: [] }],
  ] as const)("es el %s cuando es el fondo que pone la hoja de estilos", (_dibujo, fondo, lienzo, esperadas) => {
    expect(montar(fondo, { lienzo }).result.current).toEqual(esperadas);
  });

  it("no lo decide el ancho: manda el fondo aunque la pantalla sea estrecha", () => {
    expect(montar("ancha", { lienzo: DE_PIE }).result.current?.ancha).toBe(true);
  });
});

describe("lo que tapa el mapa", () => {
  it("va en las coordenadas del mapa y con aire alrededor; lo que no está marcado no cuenta", () => {
    const { result } = montar("ancha", {
      lienzo: TUMBADO,
      barra: new DOMRect(150, 70, 200, 36),
      adorno: new DOMRect(500, 300, 90, 90),
    });
    expect(result.current?.ocupado).toEqual([{ x0: 42, y0: 12, x1: 258, y1: 64 }]);
  });

  it.each([120, 250, 355])("tumbado, una ficha de %i px reserva el sitio de la más alta", (alto) => {
    // Al elegir otra cosa la ficha cambia de alto: con el suyo se moverían los puntos.
    const { result } = montar("ancha", { lienzo: TUMBADO, ficha: fichaDe(alto) });
    expect(result.current?.ocupado).toEqual([{ x0: 592, y0: 209, x1: 980, y1: 580 }]);
  });

  it.each([
    ["en su sitio", new DOMRect(16, 756, 358, 355)],
    // Con algo elegido se queda a la vista, y al desplazar la página pasa por encima del mapa.
    ["pegada al pie de la pantalla", new DOMRect(16, 300, 358, 120)],
  ])("de pie, la ficha %s solo tapa el borde que monta sobre el mapa", (_donde, ficha) => {
    const { result } = montar("alta", { lienzo: DE_PIE, ficha });
    expect(result.current?.ocupado).toEqual([{ x0: 0, y0: 708, x1: 390, y1: 800 }]);
  });

  it("lo que mide cero no tapa nada, ni siquiera la ficha", () => {
    const { result } = montar("alta", { lienzo: DE_PIE, barra: new DOMRect(16, 60, 0, 36), ficha: new DOMRect() });
    expect(result.current?.ocupado).toEqual([]);
  });
});

describe("cuándo se vuelve a medir", () => {
  it("un mapa que aún mide cero no tiene medidas, y si se queda en cero conserva las que tenía", () => {
    const { result } = montar("ancha", {});
    expect(result.current).toBeNull();

    cajas = { lienzo: TUMBADO };
    avisar();
    const medidas = result.current;
    expect(medidas).toMatchObject({ ancho: 1000, alto: 600 });

    cajas = { lienzo: new DOMRect(0, 0, 1000, 0) };
    avisar();
    expect(result.current).toBe(medidas);
  });

  it("si nada cambió devuelve el mismo objeto, para no volver a colocar el mapa", () => {
    const { result } = montar("ancha", { lienzo: TUMBADO, ficha: fichaDe(250) });
    const primeras = result.current;
    cajas = { lienzo: new DOMRect(100, 50, 1000, 600), ficha: fichaDe(355) };
    avisar();
    expect(result.current).toBe(primeras);

    cajas = { ...cajas, lienzo: new DOMRect(100, 50, 1200, 600) };
    avisar();
    expect(result.current).not.toBe(primeras);
    expect(result.current?.ancho).toBe(1200);
  });

  it("al cambiar la clave cuenta lo que ha aparecido y suelta el observador anterior", () => {
    const { result, rerender } = montar("ancha", { lienzo: TUMBADO, aviso: new DOMRect(108, 58, 100, 20) });
    expect(mirados()).toEqual([["lienzo", "barra", "ficha"]]);
    document.querySelector("[data-carta]")!.insertAdjacentHTML("beforeend", '<p id="aviso" data-ocupa></p>');

    rerender("una");
    expect(result.current?.ocupado).toEqual([]);

    rerender("otra");
    expect(result.current?.ocupado).toEqual([{ x0: 0, y0: 0, x1: 116, y1: 36 }]);
    expect(mirados()).toEqual([["lienzo", "barra", "ficha", "aviso"]]);

    cleanup();
    expect(mirados()).toEqual([]);
  });
});
