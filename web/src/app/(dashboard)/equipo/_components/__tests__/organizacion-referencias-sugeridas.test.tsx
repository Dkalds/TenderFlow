/** CU-30 — las referencias que la API propone desde las adjudicaciones a los NIF de la organización. */
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { OrganizacionReferenciasSugeridas } from "../organizacion-referencias-sugeridas";

const SUGERIDAS = [
  { organo: "Diputación de Lugo", anio: 2025, importe_eur: 480000, tecnologia: "SAP", expediente_id: "EXP-1" },
  { organo: "Concello de Vigo", anio: 2024, importe_eur: null, tecnologia: null, expediente_id: "EXP-2" },
];

function pintar({ sugeridas = SUGERIDAS, declaradas = SUGERIDAS.slice(0, 0), editable = true } = {}) {
  const onAnadir = vi.fn();
  const props = { sugeridas, declaradas, editable, onAnadir };
  return { onAnadir, ...render(<OrganizacionReferenciasSugeridas {...props} />) };
}

it("añade al borrador una referencia propuesta, o todas de una vez", () => {
  const { onAnadir } = pintar();
  expect(screen.getByText("2 contratos ganados en los últimos tres años")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Añadir Diputación de Lugo (2025) a las referencias" }));
  expect(onAnadir).toHaveBeenLastCalledWith([SUGERIDAS[0]]);
  fireEvent.click(screen.getByRole("button", { name: "Añadir todos" }));
  expect(onAnadir).toHaveBeenLastCalledWith(SUGERIDAS);
});

it("deja de proponer lo que ya está en el borrador, sin esperar al guardado", () => {
  pintar({ declaradas: [SUGERIDAS[0]] });
  expect(screen.getByText("Un contrato ganado en los últimos tres años")).toBeInTheDocument();
  expect(screen.queryByText("Diputación de Lugo")).not.toBeInTheDocument();
});

it("quien solo lee las ve sin botones", () => {
  pintar({ editable: false });
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("sin propuestas no pinta nada", () => {
  expect(pintar({ sugeridas: [] }).container).toBeEmptyDOMElement();
});
