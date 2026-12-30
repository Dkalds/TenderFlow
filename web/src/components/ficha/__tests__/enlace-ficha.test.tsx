/** CU-02 — abrir la ficha de una licitación sin salir de la lista (`enlace-ficha.tsx`). */
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { EnlaceFicha } from "../enlace-ficha";

function pulsar(ruta: string, init: MouseEventInit = {}) {
  window.history.replaceState(null, "", ruta);
  render(<EnlaceFicha idExterno="EXP 1/2026">Mantenimiento SAP</EnlaceFicha>);
  const enlace = screen.getByRole("link", { name: "Mantenimiento SAP" });
  // `fireEvent.click` devuelve `false` si alguien llamó a `preventDefault`.
  const siguio = fireEvent.click(enlace, init);
  return { enlace, siguio, params: new URLSearchParams(window.location.search) };
}

describe("EnlaceFicha", () => {
  it("abre la ficha en el panel sin salir de la pantalla ni perder su URL", () => {
    const { enlace, siguio, params } = pulsar("/resumen?ambito=madrid");

    expect(enlace).toHaveAttribute("href", "/detalle?lic=EXP%201%2F2026");
    expect(siguio).toBe(false);
    expect(window.location.pathname).toBe("/resumen");
    expect(params.get("ver")).toBe("EXP 1/2026");
    expect(params.get("ambito")).toBe("madrid");
  });

  it("con la ficha ya abierta no añade otra entrada al historial", () => {
    const { enlace } = pulsar("/resumen");
    const entradas = window.history.length;

    fireEvent.click(enlace);

    expect(window.history.length).toBe(entradas);
  });

  it.each([
    ["con Ctrl", "/resumen", { ctrlKey: true }],
    ["con ⌘", "/resumen", { metaKey: true }],
    ["en /detalle, donde `?lic=` abre su inspector,", "/detalle", {}],
  ])("%s sigue el enlace de siempre", (_caso, ruta, init) => {
    const { siguio, params } = pulsar(ruta, init);
    expect(siguio).toBe(true);
    expect(params.get("ver")).toBeNull();
  });
});
