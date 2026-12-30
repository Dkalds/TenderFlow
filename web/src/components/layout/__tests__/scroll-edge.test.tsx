/**
 * El borde de scroll (`components/layout/scroll-edge.tsx`): el cromo solo dibuja
 * separador cuando el contenido pasa por debajo, y su movimiento sigue
 * `docs/frontend-motion.md` (solo `opacity`; la entrada, más lenta que la salida).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import {
  ScrollEdge,
  ScrollEdgeProvider,
  ScrollEdgeSentinel,
  useScrollEdgeState,
} from "@/components/layout/scroll-edge";

/** jsdom no trae `IntersectionObserver`: el doble guarda qué se observa y deja disparar la callback. */
class FakeIntersectionObserver {
  static ultimo: FakeIntersectionObserver;
  target: Element | null = null;
  disconnect = vi.fn();
  unobserve = vi.fn();

  constructor(
    readonly callback: IntersectionObserverCallback,
    readonly options?: IntersectionObserverInit,
  ) {
    FakeIntersectionObserver.ultimo = this;
  }

  observe(target: Element) {
    this.target = target;
  }
}

/** Simula que el centinela entra o sale del contenedor con scroll. */
const intersecta = (visible: boolean) =>
  act(() =>
    FakeIntersectionObserver.ultimo.callback(
      [{ isIntersecting: visible } as IntersectionObserverEntry],
      {} as IntersectionObserver,
    ),
  );

const Cromo = () => <ScrollEdge active={useScrollEdgeState()} />;

/** El marco mínimo: cromo arriba, centinela dentro del contenedor con scroll. */
const Marco = () => (
  <ScrollEdgeProvider>
    <Cromo />
    <main data-testid="scroller">
      <ScrollEdgeSentinel />
      <p>contenido</p>
    </main>
  </ScrollEdgeProvider>
);

const borde = () => document.querySelector("[data-scroll-edge]")!;

beforeEach(() => {
  vi.stubGlobal("IntersectionObserver", FakeIntersectionObserver);
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ScrollEdge", () => {
  it("aparece cuando el centinela sale de vista y se retira, más rápido, al volver al tope", () => {
    render(<Marco />);
    expect(borde()).toHaveAttribute("data-scroll-edge", "off");
    expect(borde()).toHaveClass("opacity-0", "duration-150");

    intersecta(false);
    expect(borde()).toHaveAttribute("data-scroll-edge", "on");
    expect(borde()).toHaveClass("opacity-100", "duration-200", "ease-out");
    expect(borde().className).not.toMatch(/duration-\[|cubic-bezier/);

    intersecta(true);
    expect(borde()).toHaveAttribute("data-scroll-edge", "off");
  });

  it("anima solo opacidad, no ocupa alto, no lleva borde duro y el lector de pantalla no lo ve", () => {
    const { container } = render(<ScrollEdge active />);
    expect(borde()).toHaveClass("transition-opacity", "top-0");
    expect(borde().className).not.toMatch(/transition-all|translate|border-b/);
    expect(borde()).toHaveAttribute("aria-hidden", "true");
    expect(container.firstElementChild).toHaveClass("h-0");
  });

  it("sin proveedor no hay borde: un cromo suelto no separa nada", () => {
    render(<Cromo />);
    expect(borde()).toHaveAttribute("data-scroll-edge", "off");
  });
});

describe("ScrollEdgeSentinel", () => {
  it("observa el contenedor con scroll y no el viewport, no ocupa espacio y desconecta al desmontar", () => {
    const { unmount } = render(<Marco />);
    const centinela = document.querySelector("[data-scroll-edge-sentinel]");
    const { options, target, disconnect } = FakeIntersectionObserver.ultimo;
    // Con `root: null` nunca saldría de vista: el marco scrollea dentro de `<main>`.
    expect(options?.root).toBe(screen.getByTestId("scroller"));
    expect(target).toBe(centinela);
    // 1px compensado: con alto real crearía scroll en las pantallas que llenan el marco.
    expect(centinela).toHaveClass("h-px", "-mb-px");

    expect(disconnect).not.toHaveBeenCalled();
    unmount();
    expect(disconnect).toHaveBeenCalled();
  });

  it("sin IntersectionObserver no revienta y se queda sin borde", () => {
    vi.stubGlobal("IntersectionObserver", undefined);
    expect(() => render(<Marco />)).not.toThrow();
    expect(borde()).toHaveAttribute("data-scroll-edge", "off");
  });
});
