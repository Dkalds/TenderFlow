/**
 * El orden de las dos primeras filas del Resumen: lo de hoy delante, salvo que
 * la organización no tenga ninguna oportunidad. Los paneles se sustituyen por
 * su nombre: aquí solo importa quién va antes y que cambiar no los remonte.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useEffect } from "react";
import { cleanup, render, screen } from "@testing-library/react";

const estado = vi.hoisted(() => ({ sinOportunidades: false, montajes: 0 }));

vi.mock("../para-ti", () => ({
  ParaTi: function ParaTi() {
    useEffect(() => {
      estado.montajes += 1;
    }, []);
    return <div data-testid="panel">Para ti</div>;
  },
}));
vi.mock("../tus-oportunidades", () => ({
  TusOportunidades: () => <div data-testid="panel">Tus oportunidades</div>,
  useSinOportunidades: () => estado.sinOportunidades,
}));
vi.mock("../tu-dia", () => ({ TuDia: () => <div data-testid="panel">Tu día</div> }));
vi.mock("../atencion-cards", () => ({
  AtencionCards: () => null,
  ColaCierreHoy: () => <div data-testid="panel">Cierran en 48 h</div>,
  useHayCierres48h: () => false,
}));
vi.mock("../publicaciones-panel", () => ({ PublicacionesPanel: () => null }));
vi.mock("../atajos-analisis", () => ({ AtajosAnalisis: () => null }));
vi.mock("../desde-ultima-visita", () => ({ DesdeUltimaVisita: () => null }));
vi.mock("../ultimas-publicaciones", () => ({ UltimasPublicaciones: () => null }));
vi.mock("../primeros-pasos", () => ({ PrimerosPasos: () => null }));
vi.mock("@/components/asistente/barra-asistente", () => ({ BarraAsistente: () => null }));

import { ResumenView } from "../resumen-view";

const orden = () => screen.getAllByTestId("panel").map((panel) => panel.textContent);

beforeEach(() => {
  estado.sinOportunidades = false;
  estado.montajes = 0;
});
afterEach(cleanup);

describe("ResumenView", () => {
  it("con oportunidades, lo de hoy va primero", () => {
    render(<ResumenView />);
    expect(orden()).toEqual(["Tu día", "Cierran en 48 h", "Para ti", "Tus oportunidades"]);
  });

  it("sin ninguna, «Para ti» pasa delante en el DOM y nada se remonta", () => {
    const { rerender } = render(<ResumenView />);
    estado.sinOportunidades = true;
    rerender(<ResumenView />);
    expect(orden()).toEqual(["Para ti", "Tus oportunidades", "Tu día", "Cierran en 48 h"]);
    expect(estado.montajes).toBe(1);
  });
});
