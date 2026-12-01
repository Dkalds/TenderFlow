/**
 * El tooltip propio sustituye a Radix Tooltip. Diferir Radix se revirtió el
 * 2026-11-19 por tres regresiones; cada una tiene aquí su prueba:
 * el retardo compartido del grupo, el foco al pasar de un disparador al
 * siguiente y los listeners que quedaban colgados tras desmontar.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

function Fila() {
  return (
    <TooltipProvider delayDuration={300} skipDelayDuration={300}>
      {["Anterior", "Siguiente", "Última"].map((nombre) => (
        <Tooltip key={nombre}>
          <TooltipTrigger type="button">{nombre}</TooltipTrigger>
          <TooltipContent>{`Pista ${nombre}`}</TooltipContent>
        </Tooltip>
      ))}
    </TooltipProvider>
  );
}

const boton = (nombre: string) => screen.getByRole("button", { name: nombre });
// Lejos de cualquier contenido: salir hacia ahí cierra sin margen de gracia.
const LEJOS = { clientX: 5000, clientY: 5000 };

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("Tooltip", () => {
  it("el primero espera el retardo y el vecino abre al instante (retardo compartido)", () => {
    render(<Fila />);

    fireEvent.pointerMove(boton("Anterior"));
    act(() => vi.advanceTimersByTime(299));
    expect(screen.queryByRole("tooltip")).toBeNull();
    act(() => vi.advanceTimersByTime(1));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pista Anterior");
    expect(boton("Anterior")).toHaveAttribute("data-state", "delayed-open");

    fireEvent.pointerLeave(boton("Anterior"), LEJOS);
    fireEvent.pointerMove(boton("Siguiente"));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pista Siguiente");
    expect(boton("Siguiente")).toHaveAttribute("data-state", "instant-open");

    // Pasado `skipDelayDuration` sin ninguno abierto, el grupo vuelve a esperar.
    fireEvent.pointerLeave(boton("Siguiente"), LEJOS);
    act(() => vi.advanceTimersByTime(300));
    fireEvent.pointerMove(boton("Última"));
    expect(screen.queryByRole("tooltip")).toBeNull();
    act(() => vi.advanceTimersByTime(300));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pista Última");
  });

  it("con el teclado, cada disparador abre el suyo al recibir el foco y cierra el anterior", () => {
    render(<Fila />);

    act(() => boton("Anterior").focus());
    const pista = screen.getByRole("tooltip");
    expect(pista).toHaveTextContent("Pista Anterior");
    expect(boton("Anterior")).toHaveAttribute("aria-describedby", pista.id);

    act(() => boton("Siguiente").focus());
    expect(screen.getAllByRole("tooltip")).toHaveLength(1);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pista Siguiente");
    expect(boton("Anterior")).not.toHaveAttribute("aria-describedby");
    expect(boton("Siguiente")).toHaveAttribute("aria-describedby", screen.getByRole("tooltip").id);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("el foco que trae un clic no lo abre", () => {
    render(<Fila />);
    fireEvent.pointerDown(boton("Anterior"));
    act(() => boton("Anterior").focus());
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("solo hay uno abierto: el que abre por hover cierra el que abrió el foco", () => {
    render(<Fila />);
    act(() => boton("Anterior").focus());
    fireEvent.pointerMove(boton("Última"));
    expect(screen.getAllByRole("tooltip")).toHaveLength(1);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pista Última");
  });

  it("dentro de un Sheet, Escape quita la pista sin cerrar el Sheet", () => {
    const alCambiar = vi.fn();
    render(
      <Sheet open onOpenChange={alCambiar}>
        <SheetContent>
          <SheetTitle>Ficha</SheetTitle>
          <Fila />
        </SheetContent>
      </Sheet>,
    );
    act(() => boton("Anterior").focus());
    expect(screen.getByRole("tooltip")).toBeInTheDocument();

    fireEvent.keyDown(boton("Anterior"), { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(alCambiar).not.toHaveBeenCalled();

    // Sin pista abierta, el mismo Escape sí cierra el Sheet.
    fireEvent.keyDown(boton("Anterior"), { key: "Escape" });
    expect(alCambiar).toHaveBeenCalledWith(false);
  });

  it("sin TooltipProvider encima lanza, como Radix", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() =>
      render(
        <Tooltip>
          <TooltipTrigger>suelto</TooltipTrigger>
        </Tooltip>,
      ),
    ).toThrow(/TooltipProvider/);
  });

  it("al desmontar no deja listeners ni temporizadores", () => {
    const vivos = new Map<string, number>();
    for (const destino of [document, window]) {
      const anadir = destino.addEventListener.bind(destino);
      const quitar = destino.removeEventListener.bind(destino);
      vi.spyOn(destino, "addEventListener").mockImplementation((tipo, fn, opciones) => {
        vivos.set(tipo, (vivos.get(tipo) ?? 0) + 1);
        anadir(tipo, fn, opciones);
      });
      vi.spyOn(destino, "removeEventListener").mockImplementation((tipo, fn, opciones) => {
        vivos.set(tipo, (vivos.get(tipo) ?? 0) - 1);
        quitar(tipo, fn, opciones);
      });
    }
    // `vi.getTimerCount()` cuenta también los de React y Testing Library.
    const temporizadores = new Set<number>();
    const armar = window.setTimeout.bind(window);
    const desarmar = window.clearTimeout.bind(window);
    vi.spyOn(window, "setTimeout").mockImplementation(((fn: () => void, ms?: number) => {
      const id = armar(fn, ms);
      temporizadores.add(id);
      return id;
    }) as typeof window.setTimeout);
    vi.spyOn(window, "clearTimeout").mockImplementation(((id?: number) => {
      if (id !== undefined) temporizadores.delete(id);
      desarmar(id);
    }) as typeof window.clearTimeout);

    const { unmount } = render(<Fila />);
    act(() => boton("Anterior").focus());
    fireEvent.pointerMove(boton("Siguiente"));
    fireEvent.pointerLeave(boton("Siguiente"), LEJOS);
    fireEvent.pointerMove(boton("Última"));
    expect(screen.getByRole("tooltip")).toBeInTheDocument();
    // Cerrar arma el temporizador del grupo: se desmonta con él en marcha.
    fireEvent.pointerLeave(boton("Última"), LEJOS);
    expect(temporizadores.size).toBeGreaterThan(0);
    unmount();

    for (const tipo of ["pointerdown", "keydown", "scroll"]) expect(vivos.get(tipo) ?? 0).toBe(0);
    expect(temporizadores.size).toBe(0);
  });

  it("desmontado con la pista abierta, quita sus listeners", () => {
    const vivos = new Map<string, number>();
    for (const destino of [document, window]) {
      const anadir = destino.addEventListener.bind(destino);
      const quitar = destino.removeEventListener.bind(destino);
      vi.spyOn(destino, "addEventListener").mockImplementation((tipo, fn, opciones) => {
        vivos.set(tipo, (vivos.get(tipo) ?? 0) + 1);
        anadir(tipo, fn, opciones);
      });
      vi.spyOn(destino, "removeEventListener").mockImplementation((tipo, fn, opciones) => {
        vivos.set(tipo, (vivos.get(tipo) ?? 0) - 1);
        quitar(tipo, fn, opciones);
      });
    }

    const { unmount } = render(<Fila />);
    act(() => boton("Anterior").focus());
    expect(screen.getByRole("tooltip")).toBeInTheDocument();
    for (const tipo of ["pointerdown", "keydown", "scroll"]) expect(vivos.get(tipo)).toBe(1);
    unmount();

    for (const tipo of ["pointerdown", "keydown", "scroll"]) expect(vivos.get(tipo)).toBe(0);
  });
});
