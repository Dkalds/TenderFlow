/** «Preguntar», en la barra del Resumen: abre el asistente sin expediente delante. */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { BotonPreguntar } from "@/components/layout/boton-preguntar";
import { useAsistente } from "@/lib/asistente-store";

it("abre el asistente sobre todas las licitaciones aunque antes se preguntara por una, y sin preguntar nada solo", () => {
  useAsistente.setState({ contexto: { expedientes: [{ id: "EXP-1", titulo: "Otra" }], origen: "ficha" } });
  render(<BotonPreguntar />);
  expect(useAsistente.getState().abierto).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: "Preguntar" }));
  expect(useAsistente.getState()).toMatchObject({
    abierto: true,
    contexto: { expedientes: [], origen: null },
    pedido: null,
  });
});
