/** Los paneles se sustituyen por su nombre: aquí solo importa quién va antes y que cambiar no los remonte. */
import { render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { expect, it, vi } from "vitest";
import { ResumenView } from "../resumen-view";

const estado = vi.hoisted(() => ({ sinOportunidades: false, montajes: 0 }));

vi.mock("../para-ti", () => ({
  ParaTi: function ParaTi() {
    useEffect(() => void (estado.montajes += 1), []);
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

it("lo de hoy va primero; sin ninguna oportunidad «Para ti» pasa delante en el DOM y nada se remonta", () => {
  const orden = () => screen.getAllByTestId("panel").map((panel) => panel.textContent);

  const { rerender } = render(<ResumenView />);
  expect(orden()).toEqual(["Tu día", "Cierran en 48 h", "Para ti", "Tus oportunidades"]);

  estado.sinOportunidades = true;
  rerender(<ResumenView />);
  expect(orden()).toEqual(["Para ti", "Tus oportunidades", "Tu día", "Cierran en 48 h"]);
  expect(estado.montajes).toBe(1);
});
