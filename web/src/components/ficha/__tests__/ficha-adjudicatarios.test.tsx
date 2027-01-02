import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { FichaAdjudicatarios } from "@/components/ficha/ficha-adjudicatarios";
import type { Adjudicatario } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const SIN_PUBLICAR: Adjudicatario = {
  nombre: "Consultora Norte SA",
  nif: null,
  importe_adjudicado: null,
  n_ofertas_recibidas: null,
  fecha_adjudicacion: null,
  lote_numero: null,
  lote_titulo: null,
};

const ficha = (adjudicatarios: Adjudicatario[], estado = "ADJ") => (
  <FichaAdjudicatarios licitacion={{ id_externo: "EXP-1", estado, adjudicatarios } as LicitacionDetail} />
);

describe("FichaAdjudicatarios", () => {
  it("dice quién ganó cada lote, con NIF, importe y ofertas", () => {
    render(
      ficha([
        {
          nombre: "Integra SL",
          nif: "B12345678", // pragma: allowlist secret -- NIF de prueba
          importe_adjudicado: 80000,
          n_ofertas_recibidas: 3,
          fecha_adjudicacion: "2026-10-01",
          lote_numero: "1",
          lote_titulo: "Mantenimiento",
        },
        { ...SIN_PUBLICAR, lote_numero: "2" },
        { ...SIN_PUBLICAR, n_ofertas_recibidas: 1 },
      ]),
    );

    expect(screen.getByRole("heading", { name: "Adjudicación" })).toBeInTheDocument();
    expect(screen.getByText("Integra SL")).toBeInTheDocument();
    expect(screen.getByText("B12345678")).toBeInTheDocument(); // pragma: allowlist secret -- NIF de prueba
    expect(screen.getByText(/Lote 1 · Mantenimiento.*3 ofertas/)).toBeInTheDocument();
    // Lo que la fuente no publicó se dice, no se rellena con un cero.
    expect(screen.getByText(/Lote 2 · importe no publicado · ofertas no publicadas/)).toBeInTheDocument();
    expect(screen.getByText(/1 oferta(?!s)/)).toBeInTheDocument();
  });

  it("el lote que no ganó nadie lo dice, junto a los que sí tienen ganador", () => {
    render(
      <FichaAdjudicatarios
        licitacion={
          {
            id_externo: "EXP-1",
            estado: "RES",
            adjudicatarios: [{ ...SIN_PUBLICAR, lote_numero: "1" }],
            sin_adjudicar: [
              { lote_numero: "2", motivo: "desierto", n_ofertas_recibidas: 0, fecha: "2026-10-01" },
              { lote_numero: "3", motivo: "renuncia" },
            ],
          } as LicitacionDetail
        }
      />,
    );
    expect(screen.getByText("Consultora Norte SA")).toBeInTheDocument();
    expect(screen.getByText("Desierto")).toBeInTheDocument();
    expect(screen.getByText("Lote 2 · 0 ofertas · con fecha 1 oct 2026")).toBeInTheDocument();
    expect(screen.getByText("El órgano renunció a contratar")).toBeInTheDocument();
    expect(screen.getByText("Lote 3 · ofertas no publicadas")).toBeInTheDocument();
  });

  it("de un expediente desierto no dice que consta como adjudicado", () => {
    render(
      <FichaAdjudicatarios
        licitacion={
          {
            id_externo: "EXP-1",
            estado: "RES",
            adjudicatarios: [],
            sin_adjudicar: [{ motivo: "desierto" }],
          } as unknown as LicitacionDetail
        }
      />,
    );
    expect(screen.getByText("Desierto")).toBeInTheDocument();
    expect(screen.queryByText(/consta como adjudicado/)).toBeNull();
  });

  it("adjudicado sin adjudicatario publicado lo dice; abierto no pinta nada", () => {
    const { container, rerender } = render(ficha([]));
    expect(screen.getByText("La fuente no ha publicado el adjudicatario")).toBeInTheDocument();

    rerender(ficha([], "PUB"));
    expect(container).toBeEmptyDOMElement();
  });
});
