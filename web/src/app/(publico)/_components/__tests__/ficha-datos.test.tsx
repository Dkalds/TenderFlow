import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { LicitacionPublica } from "@/lib/publico-api";
import { DatosDelAnuncio } from "../ficha-datos";

const ORGANO = "Ayuntamiento de Sepúlveda";

function pintar(organo_contratacion: string | null, organo_slug: string | null) {
  const lic = { titulo: "Mantenimiento del sistema de citas", organo_contratacion, organo_slug };
  render(<DatosDelAnuncio lic={lic as unknown as LicitacionPublica} />);
}

describe("DatosDelAnuncio", () => {
  it("el órgano enlaza a su página con el slug del backend, el que filtra la página del órgano", () => {
    pintar(ORGANO, "ayuntamiento-de-sepulveda");
    expect(screen.getByRole("link", { name: ORGANO })).toHaveAttribute(
      "href",
      "/licitaciones/organo/ayuntamiento-de-sepulveda",
    );
  });

  it("sin slug el órgano se muestra sin enlace", () => {
    pintar(ORGANO, null);
    expect(screen.getByText(ORGANO)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("sin órgano no ocupa hueco", () => {
    pintar(null, null);
    expect(screen.queryByText("Órgano de contratación")).not.toBeInTheDocument();
  });
});
