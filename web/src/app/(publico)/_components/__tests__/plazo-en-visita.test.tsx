import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render } from "@testing-library/react";

import { plazoPresentacion } from "../plazo";
import { PlazoEnFicha, PlazoEnFila } from "../plazo-en-visita";

const LIC = { fecha_limite: "2026-08-29T14:00:00+02:00", estado: "PUB" };
/** El de una copia ISR generada el día antes del cierre. */
const SERVIDO = plazoPresentacion(LIC, new Date("2026-08-28T10:00:00+02:00"))!;

/** Lo que trae el HTML guardado y lo que se lee tras hidratarlo en `visita`. */
function abrirCopiaVieja(pieza: React.ReactElement, visita: string) {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(visita));
  const container = document.createElement("div");
  document.body.append(container);
  container.innerHTML = renderToString(pieza);
  const servido = container.textContent;
  render(pieza, { container, hydrate: true });
  return { servido, container };
}

describe("el plazo de una copia vieja", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("en una fila, lo que ya venció deja de anunciar días", () => {
    const errores = vi.spyOn(console, "error");
    const { servido, container } = abrirCopiaVieja(
      <PlazoEnFila servido={SERVIDO} lic={LIC} cerrado="Plazo cerrado el" />,
      "2026-08-30T09:00:00+02:00",
    );
    expect(servido).toBe("Hasta el 29 ago 2026 · cierra mañana");
    expect(container.textContent).toBe("Plazo cerrado el 29 ago 2026");
    // Ni un desajuste de hidratación: se hidrata con lo servido y luego se corrige.
    expect(errores).not.toHaveBeenCalled();
  });

  it("en la ficha, el rótulo y los días son los de la visita", () => {
    const ficha = (
      <dl>
        <PlazoEnFicha servido={SERVIDO} lic={LIC} />
      </dl>
    );
    expect(abrirCopiaVieja(ficha, "2026-08-29T09:00:00+02:00").container.textContent).toBe(
      "Fecha límite29 ago 2026cierra hoy",
    );
    expect(abrirCopiaVieja(ficha, "2026-08-29T15:00:00+02:00").container.textContent).toBe("Plazo cerrado29 ago 2026");
  });
});
