/** CU-63 — quién se presentó a una licitación adjudicada, la siga alguien o no. */
import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import { FichaLicitadores } from "@/components/ficha/ficha-licitadores";
import { fetchPorRuta, renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
// Una respuesta real de la API: `make check-api-contract` la valida contra su esquema.
import respuesta from "@/test/fixtures/licitacion-licitadores.json";

function montar(ofertas: number | null, acta: object = respuesta) {
  const fetchMock = fetchPorRuta([/licitadores/, acta]);
  const licitacion = { id_externo: "EXP-1", adjudicatarios: [{ nombre: "Alfa SL", n_ofertas_recibidas: ofertas }] };
  const { container } = renderConQuery(<FichaLicitadores licitacion={licitacion as unknown as LicitacionDetail} />);
  return { container, fetchMock };
}

describe("FichaLicitadores", () => {
  it("dice quién ganó, quién perdió, a qué precio y de qué página sale", async () => {
    montar(3);

    const tabla = within(await screen.findByRole("table", { name: "Puntuaciones del acta de la mesa · Lote 1" }));
    expect(tabla.getByRole("row", { name: /ALFA SISTEMES.*Ganadora.*93,33.*52\.406/ })).toBeInTheDocument();
    expect(tabla.getByRole("row", { name: /BETA DADES.*80.*61\.00/ })).toBeInTheDocument();
    expect(tabla.getByRole("row", { name: /GAMMA NUVOL.*Excluida/ })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "la página 1" })).toHaveLength(2);
    // Aquí nadie marca su empresa: eso es de la oportunidad.
    expect(screen.queryByRole("button", { name: /empresa/ })).toBeNull();
  });

  it("con solo los nombres no pinta columnas de puntos ni de oferta vacías", async () => {
    montar(null);

    const tabla = within(await screen.findByRole("table", { name: "Empresas presentadas · Lote 2" }));
    expect(tabla.getAllByRole("columnheader")).toHaveLength(1);
    expect(tabla.getByText("ALFA SISTEMES, S.L.")).toBeInTheDocument();
  });

  it.each([
    ["sin_acta", /No hemos encontrado el acta/],
    ["pendiente", /Todavía no hemos leído el acta/],
  ])("no confunde buscada y no encontrada con aún sin leer: %s", async (estado, texto) => {
    montar(4, { estado, lotes: [] });
    expect(await screen.findByText(texto)).toBeInTheDocument();
  });

  it("con una sola oferta no pregunta ni pinta nada", () => {
    const { container, fetchMock } = montar(1);
    expect(container).toBeEmptyDOMElement();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
