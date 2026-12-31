/** Lo que promete `medidas`: nada en el HTML del servidor, y la medida puesta en cuanto hay cliente. */
import { act, render } from "@testing-library/react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { expect, it } from "vitest";

import { medidas } from "@/lib/medidas";

const Barra = ({ alto }: { alto: string }) => <i ref={medidas({ height: alto, "--cima": alto })} />;
const barraDe = (caja: Element) => caja.querySelector("i")!;

it("no emite un atributo `style` en servidor, y al hidratar la medida se aplica", async () => {
  const caja = document.createElement("div");
  caja.innerHTML = renderToString(<Barra alto="40%" />);
  expect(caja.innerHTML).toBe("<i></i>");
  await act(async () => hydrateRoot(caja, <Barra alto="40%" />));
  expect(barraDe(caja).style.height).toBe("40%");
});

it("sigue al dato cuando cambia", () => {
  const { container, rerender } = render(<Barra alto="40%" />);
  rerender(<Barra alto="55%" />);
  expect(barraDe(container).style.height).toBe("55%");
  expect(barraDe(container).style.getPropertyValue("--cima")).toBe("55%");
});
