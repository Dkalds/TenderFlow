import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MapaComunidades } from "../mapa-comunidades";

const CCAA = [
  { slug: "comunidad-de-madrid", nombre: "Comunidad de Madrid", total: 1234 },
  { slug: "galicia", nombre: "Galicia", total: 56 },
];

describe("MapaComunidades", () => {
  it("enlaza cada comunidad con hub a su página y deja las demás sin enlace", () => {
    render(<MapaComunidades ccaa={CCAA} />);

    // El hub llega con el nombre de la fuente; el mapa lo coloca igual.
    expect(screen.getByRole("link", { name: "Madrid, licitaciones: 1234" })).toHaveAttribute(
      "href",
      "/licitaciones/comunidad-de-madrid",
    );
    expect(screen.getAllByRole("link")).toHaveLength(2);
  });

  it("en la portada cuenta los concursos en plazo, no el total", () => {
    render(<MapaComunidades ccaa={[{ ...CCAA[0], en_plazo: 7 }, CCAA[1]]} enPlazo />);

    expect(screen.getByRole("link", { name: "Madrid, concursos en plazo: 7" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Galicia, concursos en plazo: 0" })).toBeInTheDocument();
    expect(screen.getByText("Concursos en plazo")).toBeInTheDocument();
  });

  it("junto a la lista no repite sus enlaces al teclado ni al lector de pantalla", () => {
    const { container } = render(<MapaComunidades ccaa={CCAA} junto />);

    expect(screen.queryAllByRole("link")).toHaveLength(0);
    for (const enlace of container.querySelectorAll("a")) expect(enlace).toHaveAttribute("tabindex", "-1");
  });
});
