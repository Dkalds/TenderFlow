/**
 * El salto a un panel de «Organización» desde un enlace con fragmento.
 *
 * jsdom no mide: aquí se comprueba cuándo se salta y cuándo se deja de saltar.
 * Dónde cae la vista lo prueba `lib/__tests__/llevar-a.test.ts`.
 */
import * as React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
const { llevarA } = vi.hoisted(() => ({ llevarA: vi.fn() }));
vi.mock("@/lib/llevar-a", () => ({ llevarA }));

import { irA } from "@/test/navegacion-superficial";
import { useSaltoAlPanel } from "../use-salto-al-panel";

let crecer: () => void = () => {};

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      vivo = true;
      constructor(avisar: () => void) {
        crecer = () => {
          if (this.vivo) avisar();
        };
      }
      observe() {
        crecer();
      }
      disconnect() {
        this.vivo = false;
      }
    },
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  llevarA.mockClear();
  irA("/equipo");
});

function Pestana() {
  const contenido = React.useRef<HTMLDivElement>(null);
  useSaltoAlPanel(contenido, 7);
  return <div ref={contenido}>paneles</div>;
}

describe("useSaltoAlPanel", () => {
  it("vuelve a llevar al panel si los de encima crecen al cargar", () => {
    irA("/equipo?tab=organizacion#capacidad");
    render(<Pestana />);
    expect(llevarA).toHaveBeenLastCalledWith("capacidad");

    crecer();
    expect(llevarA).toHaveBeenCalledTimes(2);
  });

  it.each(["wheel", "touchStart", "pointerDown", "keyDown"] as const)(
    "deja de hacerlo en cuanto la persona se mueve (%s)",
    (gesto) => {
      irA("/equipo?tab=organizacion#capacidad");
      render(<Pestana />);
      fireEvent[gesto](screen.getByText("paneles"));

      crecer();
      expect(llevarA).toHaveBeenCalledTimes(1);
    },
  );

  it("deja de hacerlo a los diez segundos aunque nadie toque nada", () => {
    vi.useFakeTimers();
    irA("/equipo?tab=organizacion#capacidad");
    render(<Pestana />);
    vi.advanceTimersByTime(10_000);

    crecer();
    expect(llevarA).toHaveBeenCalledTimes(1);
  });

  it("sin fragmento no mueve nada", () => {
    irA("/equipo?tab=organizacion");
    render(<Pestana />);
    expect(llevarA).not.toHaveBeenCalled();
  });

  it("un segundo enlace con la pestaña abierta lleva al panel nuevo", () => {
    irA("/equipo?tab=organizacion#capacidad");
    render(<Pestana />);
    fireEvent.keyDown(document.body);

    // El doble solo repinta si cambia la query; Next lo hace con cada URL.
    act(() => irA("/equipo?tab=organizacion&x=1#pesos"));
    expect(llevarA).toHaveBeenLastCalledWith("pesos");
  });
});
