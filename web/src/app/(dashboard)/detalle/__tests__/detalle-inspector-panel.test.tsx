/** El panel de al lado entre una ficha y la siguiente: si se fuera mientras llega, la lista se ensancharía y se encogería. */
import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DetalleInspectorPanel } from "../_components/detalle-inspector-panel";

const pintar = (cargando: boolean) =>
  render(
    <DetalleInspectorPanel
      modo="anclado"
      licitacion={null}
      cargando={cargando}
      onClose={vi.fn()}
      onExpandir={vi.fn()}
    />,
  ).container;

it("con una ficha en camino guarda el sitio, y sin ninguna se va", () => {
  expect(pintar(true).querySelector("[aria-busy='true']")).not.toBeNull();
  expect(pintar(false)).toBeEmptyDOMElement();
});
