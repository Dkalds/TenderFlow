import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { FichaFuente } from "@/components/ficha/ficha-secciones";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const ficha = (url: string | null) => (
  <FichaFuente
    licitacion={{ id_externo: "EXP-1", url, fuente: "placsp", fecha_actualizacion_fuente: null } as LicitacionDetail}
  />
);

// La URL la escribe quien publica en PLACSP/TED: un enlace que ejecute algo no se ofrece.
describe("FichaFuente", () => {
  it("enlaza al anuncio cuando la URL es http(s)", () => {
    render(ficha("https://contrataciondelestado.es/exp-1"));
    expect(screen.getByRole("link")).toHaveAttribute("href", "https://contrataciondelestado.es/exp-1");
  });

  it.each(["javascript:alert(1)", "data:text/html,<script>", "//otro-host.example/x", null])(
    "con %s no pinta enlace",
    (url) => {
      const { container } = render(ficha(url));
      expect(container.querySelector("a")).toBeNull();
    },
  );
});
