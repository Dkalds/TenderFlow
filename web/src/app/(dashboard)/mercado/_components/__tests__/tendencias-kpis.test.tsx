import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TendenciasKpis } from "../tendencias-kpis";

const SIN_VARIACION = {
  totalCount: 0,
  totalImporte: 0,
  yoyCount: null,
  yoyImporte: null,
  mesPico: undefined,
};
const MOTIVO = "Sin un año anterior comparable";

it("explica el guion cuando la respuesta llega sin variación", () => {
  render(<TendenciasKpis {...SIN_VARIACION} isLoading={false} />);
  expect(screen.getAllByText(MOTIVO)).toHaveLength(2);
});

it("mientras carga no afirma que falte el año anterior", () => {
  render(<TendenciasKpis {...SIN_VARIACION} isLoading />);
  expect(screen.queryByText(MOTIVO)).toBeNull();
});
