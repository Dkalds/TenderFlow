/** Las piezas del mapa que en la pantalla montada no salen de todas sus formas (`resumen-view.test.tsx`). */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { cierre } from "../../_lib/__tests__/cierre";
import { CuentaAtras } from "../mapa-rotulos";
import { Marca } from "../marca";

it.each([
  [1, "1 día"],
  [8, "8 días"],
])("con %i por delante la cuenta dice «%s»", (dias, dice) => {
  render(
    <svg>
      <CuentaAtras rumbo={{ desde: [0, 0], hasta: [300, 0], giro: 0 }} dias={dias} />
    </svg>,
  );
  expect(screen.getByText(dice)).toBeInTheDocument();
});

it("la que va sin nombre no escribe nada en el mapa, y quien no ve sabe de quién es", () => {
  const onElegir = vi.fn();
  render(
    <svg>
      <Marca
        cierre={cierre({ clase: "parati", score: 79.4, banda: "Caliente", sinNombre: true })}
        sitio={{ id: "EXP-1", x: 400, y: 200, lado: null }}
        nombre={[]}
        elegida={false}
        apagada={false}
        onElegir={onElegir}
      />
    </svg>,
  );
  const marca = screen.getByRole("button", {
    name: /^Ayuntamiento de Vigo\. Para ti, Score 79\. Soporte de sistemas, .*Cierra el 8 ene$/,
  });
  expect(marca).toHaveTextContent("");
  fireEvent.keyDown(marca, { key: "Enter" });
  expect(onElegir).toHaveBeenCalledOnce();
});

it.each([
  ["der", "start", "32"],
  ["izq", "end", "-32"],
  ["abajo", "middle", "0"],
] as const)("el nombre de una marca se escribe del lado que le tocó: %s", (lado, ancla, x) => {
  render(
    <svg>
      <Marca
        cierre={cierre()}
        sitio={{ id: "EXP-1", x: 400, y: 200, lado }}
        nombre={["Ayto. de Vigo"]}
        elegida={false}
        apagada={false}
        onElegir={vi.fn()}
      />
    </svg>,
  );
  const nombre = screen.getByText("Ayto. de Vigo");
  expect(nombre).toHaveAttribute("x", x);
  expect(nombre.parentElement).toHaveAttribute("text-anchor", ancla);
});
