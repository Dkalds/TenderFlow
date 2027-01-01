import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TitularRenovaciones } from "../renovaciones/titular-renovaciones";

it.each([
  // Sin la cifra es una pregunta: un cero de relleno afirmaría algo que no se sabe.
  [undefined, "Qué contratos vencen y quién los tiene"],
  [{ contratos_venciendo: 0, importe_en_juego: 0 }, "Ningún contrato vence en los próximos 6 meses"],
  [{ contratos_venciendo: 1, importe_en_juego: 0 }, "1 contrato vence en los próximos 6 meses"],
  [
    { contratos_venciendo: 4812, importe_en_juego: 2_500_000 },
    /^4812 contratos vencen en los próximos 6 meses: 2,5 M € en juego$/,
  ],
])("con %j dice «%s»", (totales, texto) => {
  render(
    <TitularRenovaciones totales={totales} meses="6" detalle="">
      {null}
    </TitularRenovaciones>,
  );
  expect(screen.getByRole("heading")).toHaveTextContent(texto);
});
