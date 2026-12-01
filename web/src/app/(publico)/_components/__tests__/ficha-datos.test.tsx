import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { LicitacionPublica } from "@/lib/publico-api";
import { DatosDelAnuncio } from "../ficha-datos";

/**
 * La ficha enlaza al órgano con el slug que da el backend, no con uno
 * calculado aquí: es el que filtra la página del órgano.
 */
function lic(organo: string | null, slug: string | null): LicitacionPublica {
  return {
    titulo: "Mantenimiento del sistema de citas",
    organo_contratacion: organo,
    organo_slug: slug,
  } as unknown as LicitacionPublica;
}

describe("DatosDelAnuncio", () => {
  it("el órgano enlaza a su página con el slug del backend", () => {
    render(<DatosDelAnuncio lic={lic("Ayuntamiento de Sepúlveda", "ayuntamiento-de-sepulveda")} />);

    expect(screen.getByRole("link", { name: "Ayuntamiento de Sepúlveda" })).toHaveAttribute(
      "href",
      "/licitaciones/organo/ayuntamiento-de-sepulveda",
    );
  });

  it("sin slug el órgano se muestra sin enlace", () => {
    render(<DatosDelAnuncio lic={lic("Ayuntamiento de Sepúlveda", null)} />);

    expect(screen.getByText("Ayuntamiento de Sepúlveda")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("sin órgano no ocupa hueco", () => {
    render(<DatosDelAnuncio lic={lic(null, null)} />);

    expect(screen.queryByText("Órgano de contratación")).not.toBeInTheDocument();
  });
});
