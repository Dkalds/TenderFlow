import type { ComponentProps } from "react";
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { EnlacePrecargaIntencion } from "../enlace-precarga-intencion";

/** El valor de `prefetch` que recibe `next/link` no deja rastro en el DOM: este doble lo expone. */
vi.mock("next/link", () => ({
  default: ({ prefetch, children, ...resto }: { prefetch?: boolean | null } & ComponentProps<"a">) => (
    <a data-prefetch={prefetch === null ? "auto" : String(prefetch)} {...resto}>
      {children}
    </a>
  ),
}));

it.each([
  ["el puntero", fireEvent.mouseEnter, "onMouseEnter"],
  ["el foco de teclado", fireEvent.focus, "onFocus"],
  ["el primer toque", fireEvent.touchStart, "onTouchStart"],
])("no precarga al entrar en pantalla; con %s sí, y conserva el manejador de quien lo usa", (_caso, gesto, prop) => {
  const manejador = vi.fn();
  render(
    <EnlacePrecargaIntencion href="/licitaciones/madrid/ficha/abc" {...{ [prop]: manejador }}>
      Ficha
    </EnlacePrecargaIntencion>,
  );
  const enlace = screen.getByRole("link", { name: "Ficha" });
  expect(enlace).toHaveAttribute("href", "/licitaciones/madrid/ficha/abc");
  expect(enlace).toHaveAttribute("data-prefetch", "false");

  gesto(enlace);

  expect(enlace).toHaveAttribute("data-prefetch", "auto");
  expect(manejador).toHaveBeenCalledTimes(1);
});
