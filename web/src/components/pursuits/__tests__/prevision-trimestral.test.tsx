import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { PrevisionTrimestral } from "@/components/pursuits/prevision-trimestral";
import { trimestreDe } from "@/lib/utils";

const PASADO = { clave: "2026-Q2", etiqueta: "T2 2026", valor: 100 };
const ACTUAL = { clave: "2026-Q4", etiqueta: "T4 2026", valor: 300 };
const HOY = new Date(2026, 9, 9);

it("marca con retraso los trimestres anteriores al actual, y sin ellos no hay aviso", () => {
  const { rerender } = render(<PrevisionTrimestral ahora={HOY} prevision={[PASADO, ACTUAL]} />);
  expect(screen.getAllByText("con retraso")).toHaveLength(1);
  expect(screen.getByText(/la fecha prevista ya pasó/)).toBeInTheDocument();
  rerender(<PrevisionTrimestral ahora={HOY} prevision={[ACTUAL]} />);
  expect(screen.queryByText("con retraso")).toBeNull();
});

it("el trimestre de una fecha", () => {
  expect(trimestreDe(new Date(2026, 0, 1))).toBe("2026-Q1");
  expect(trimestreDe(new Date(2026, 11, 31))).toBe("2026-Q4");
});
