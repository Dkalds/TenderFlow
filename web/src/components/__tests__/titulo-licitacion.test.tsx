import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TituloLicitacion } from "../titulo-licitacion";

describe("TituloLicitacion", () => {
  it("atenúa la fórmula sin alterar el título publicado", () => {
    const titulo = "El objeto del contrato es la contratación del servicio de soporte SAP";
    const { container } = render(<TituloLicitacion titulo={titulo} />);
    expect(container.textContent).toBe(titulo);
    expect(screen.getByText("El objeto del contrato es la contratación del").className).toContain(
      "text-muted-foreground",
    );
  });

  it("en una línea salta la fórmula a la vista, pero no para el lector de pantalla", () => {
    const { container } = render(
      <TituloLicitacion titulo="El objeto del contrato es el suministro de licencias" unaLinea="siempre" />,
    );
    expect(container.querySelector(".sr-only")?.textContent).toBe("El objeto del contrato es el ");
    const leido = container.cloneNode(true) as HTMLElement;
    leido.querySelector("[aria-hidden]")?.remove();
    expect(leido.textContent).toBe("El objeto del contrato es el suministro de licencias");
  });

  it("un espacio publicado como entidad HTML se lee como un espacio", () => {
    const { container } = render(<TituloLicitacion titulo={"Estructuración y&nbsp;digitalización"} />);
    expect(container.textContent).toBe("Estructuración y digitalización");
  });

  it("un título sin fórmula sale tal cual", () => {
    const { container } = render(<TituloLicitacion titulo="Soporte ServiceNow" />);
    expect(container.innerHTML).toBe("Soporte ServiceNow");
  });
});
