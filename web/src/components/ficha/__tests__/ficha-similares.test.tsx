import { afterEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import { FichaSimilares } from "@/components/ficha/ficha-similares";
import { fetchPorRuta, renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import { callUrl } from "@/hooks/__tests__/fetch-call";

// Con barra y espacio: en la URL viaja codificado.
const ID = "PA-S 2026/000058";

afterEach(() => vi.unstubAllGlobals());

describe("FichaSimilares", () => {
  it("lista los parecidos con su enlace y dice sobre cuántos y cómo se ordenaron", async () => {
    const fetchMock = fetchPorRuta([
      /./,
      {
        licitacion_id: ID,
        predecesor: null,
        similares: [
          {
            id_externo: "EXP-OTRO",
            titulo: "Mantenimiento SAP S/4HANA",
            organo_contratacion: "Diputación de Cádiz",
            cpv: "72267100",
            importe: 120000,
            estado: "PUB",
            fecha_publicacion: "2026-08-01",
            score: 0.6,
          },
        ],
        metodo: "fts",
        n: 14,
      },
    ]);
    renderConQuery(<FichaSimilares licitacionId={ID} />);

    const enlace = await screen.findByRole("link", { name: /Mantenimiento SAP S\/4HANA/ });
    expect(enlace).toHaveAttribute("href", "/detalle?lic=EXP-OTRO");
    expect(screen.getByText(/Diputación de Cádiz/)).toBeInTheDocument();
    expect(
      screen.getByText(/14 expedientes del mismo CPV evaluados, ordenados por palabras en común/),
    ).toBeInTheDocument();
    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/licitaciones/PA-S%202026%2F000058/similares?limit=5");
  });

  it("sin candidatos dice que no había con qué comparar", async () => {
    fetchPorRuta([/./, { licitacion_id: ID, predecesor: null, similares: [], metodo: "fts", n: 0 }]);
    renderConQuery(<FichaSimilares licitacionId={ID} />);
    expect(await screen.findByText("No hay otros expedientes del mismo CPV con los que comparar.")).toBeInTheDocument();
  });
});
