/** CU-30 — la fila de un papel: el tipo decide qué se pregunta. */
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { cambioDeTipo, filaDocumento } from "../capacidad-documento";

const fila = { nombre: "", tipo: "certificacion_tecnica" as const, ambito: "team" as const, vigente_hasta: null };

it("al elegir documentación administrativa la deja de empresa y sugiere el nombre", () => {
  const administrativa = { tipo: "corriente_aeat", ambito: "company" };
  expect(cambioDeTipo(fila, "corriente_aeat")).toEqual({ ...administrativa, nombre: "Al corriente con la AEAT" });
  // Lo que alguien ya escribió no se pisa.
  expect(cambioDeTipo({ ...fila, nombre: "AEAT 2026" }, "corriente_aeat")).toEqual(administrativa);
});

it("solo una certificación técnica pregunta el ámbito", () => {
  const { rerender } = render(<div>{filaDocumento(fila, vi.fn())}</div>);
  expect(screen.getByText("Ámbito")).toBeInTheDocument();

  rerender(<div>{filaDocumento({ ...fila, tipo: "rolece", ambito: "company" }, vi.fn())}</div>);
  expect(screen.queryByText("Ámbito")).not.toBeInTheDocument();
  expect(screen.getByText("Tipo")).toBeInTheDocument();
});
