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

  it("dice la duración en castellano y el CPV con su nombre si lo hay", () => {
    const lic = { duracion_valor: 36, duracion_unidad: "MON", cpv: "72263000-6" } as unknown as LicitacionPublica;
    const conNombre = { ...lic, cpv_nombre: "Servicios de implementación de software" };
    const { rerender } = render(<DatosDelAnuncio lic={conNombre} />);
    const cpv = () => screen.getByText("CPV").nextElementSibling;

    expect(screen.getByText("Duración").nextElementSibling).toHaveTextContent(/^36 meses$/);
    expect(cpv()).toHaveTextContent(/^72263000-6 Servicios de implementación de software$/);
    rerender(<DatosDelAnuncio lic={lic} />);
    expect(cpv()).toHaveTextContent(/^72263000-6$/);
  });

  it("sin órgano no ocupa hueco", () => {
    pintar(null, null);
    expect(screen.queryByText("Órgano de contratación")).not.toBeInTheDocument();
  });
});
