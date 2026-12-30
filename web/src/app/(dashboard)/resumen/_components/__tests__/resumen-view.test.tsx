/**
 * El orden de las dos primeras filas del Resumen: lo de hoy delante, salvo que
 * la organización no tenga ninguna oportunidad. Los paneles se sustituyen por
 * su nombre: aquí solo importa quién va antes y que cambiar no los remonte.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useEffect } from "react";
import { cleanup, render, screen } from "@testing-library/react";

const estado = vi.hoisted(() => ({ sinOportunidades: false, pasoPideElPerfil: false, montajes: 0 }));

vi.mock("../para-ti", () => ({
  ParaTi: function ParaTi({ avisarSinPerfil }: { avisarSinPerfil: boolean }) {
    useEffect(() => {
      estado.montajes += 1;
    }, []);
    return (
      <>
        <div data-testid="panel">Para ti</div>
        {avisarSinPerfil && <p>Lo pide el aviso</p>}
      </>
    );
  },
  useFaltaPerfil: () => true,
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
vi.mock("../primeros-pasos", () => ({
  PrimerosPasos: ({ posicion, sinPerfil }: { posicion: string; sinPerfil?: boolean }) =>
    posicion === "arriba" && sinPerfil ? <p>Lo pide el paso</p> : null,
  usePasoPideElPerfil: () => estado.pasoPideElPerfil,
}));
vi.mock("@/components/asistente/barra-asistente", () => ({ BarraAsistente: () => null }));

import { ResumenView } from "../resumen-view";

const orden = () => screen.getAllByTestId("panel").map((panel) => panel.textContent);

beforeEach(() => {
  estado.sinOportunidades = false;
  estado.pasoPideElPerfil = false;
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

  it("que falte el perfil de la empresa se dice una sola vez", () => {
    const { rerender } = render(<ResumenView />);
    expect(screen.getByText("Lo pide el aviso")).toBeInTheDocument();
    expect(screen.queryByText("Lo pide el paso")).toBeNull();

    estado.pasoPideElPerfil = true;
    rerender(<ResumenView />);
    expect(screen.getByText("Lo pide el paso")).toBeInTheDocument();
    expect(screen.queryByText("Lo pide el aviso")).toBeNull();
  });
});
