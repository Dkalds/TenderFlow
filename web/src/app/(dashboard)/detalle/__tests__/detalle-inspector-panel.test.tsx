/** CU-02 — el inspector de Licitaciones desde el clic: mientras llega la ficha y cuando no llega. */
import type { ComponentProps } from "react";
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/components/detail-inspector", () => ({
  DetailInspector: ({ licitacion }: { licitacion: { titulo: string } }) => (
    <>
      <h2>Entera: {licitacion.titulo}</h2>
      <button aria-label="Cerrar ficha" />
    </>
  ),
}));

import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { DetalleInspectorPanel } from "../_components/detalle-inspector-panel";
import { licitacion } from "../_lib/en-plazo/__tests__/fixtures";

const FILA = licitacion({
  id_externo: "a",
  titulo: "Soporte SAP",
  organo_contratacion: "Ayuntamiento de Huesca",
  importe: 100_000,
});

function pintar(props: Partial<ComponentProps<typeof DetalleInspectorPanel>> = {}) {
  const fns = { onReintentar: vi.fn(), onClose: vi.fn(), onExpandir: vi.fn() };
  const panel = (otras: typeof props) => (
    <DetalleInspectorPanel
      modo="anclado"
      idExterno="a"
      fila={FILA}
      licitacion={null}
      error={null}
      {...fns}
      {...otras}
    />
  );
  const { rerender } = render(panel(props));
  return { ...fns, pasarA: (otras: typeof props) => rerender(panel(otras)) };
}
const ficha = () => within(screen.getByRole("complementary", { name: "Ficha de la licitación" }));

it.each(["anclado", "sheet"] as const)("mientras llega, %s, enseña lo que sabe la lista y se puede cerrar", (modo) => {
  const { onClose } = pintar({ modo });
  expect(screen.getByRole("complementary", { name: "Ficha de la licitación" })).toHaveAttribute("aria-busy", "true");
  expect(ficha().getByRole("heading", { name: "Soporte SAP" })).toBeInTheDocument();
  expect(ficha().getByText("Ayuntamiento de Huesca")).toBeInTheDocument();
  expect(ficha().getByText(/100\.000/)).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  fireEvent.click(ficha().getByRole("button", { name: "Cerrar ficha" }));
  expect(onClose).toHaveBeenCalledOnce();
});

it("si falla lo dice al lado de la lista, con qué licitación era y cómo reintentar", () => {
  const { onReintentar } = pintar({ error: new Error("500") });
  expect(ficha().getByRole("heading", { name: "Soporte SAP" })).toBeInTheDocument();
  expect(ficha().getByRole("alert")).toHaveTextContent("No se pudo cargar la licitación");
  fireEvent.click(ficha().getByRole("button", { name: "Reintentar" }));
  expect(onReintentar).toHaveBeenCalledOnce();
});

it("el foco que estaba dentro se queda en la ficha al reintentar y al llegar; el que estaba en la lista no se mueve", async () => {
  const ENTERA = { licitacion: { id_externo: "a", titulo: "Soporte SAP" } as LicitacionDetail };
  const { pasarA } = pintar({ error: new Error("500") });
  const cerrar = () => screen.getByRole("button", { name: "Cerrar ficha" });
  ficha().getByRole("button", { name: "Reintentar" }).focus();
  pasarA({});
  await waitFor(() => expect(cerrar()).toHaveFocus());
  pasarA(ENTERA);
  expect(screen.getByRole("heading", { name: "Entera: Soporte SAP" })).toBeInTheDocument();
  await waitFor(() => expect(cerrar()).toHaveFocus());

  cerrar().blur();
  pasarA({});
  pasarA(ENTERA);
  await Promise.resolve();
  expect(document.body).toHaveFocus();
});

it("de un enlace a una que no está en la lista, dice su expediente", () => {
  pintar({ idExterno: "2026/0410", fila: undefined });
  expect(ficha().getByRole("heading", { name: "2026/0410" })).toBeInTheDocument();
});

it("con la ficha, la entera; sin ninguna abierta, nada", () => {
  pintar({ licitacion: { id_externo: "a", titulo: "Soporte SAP" } as LicitacionDetail });
  expect(screen.getByRole("heading", { name: "Entera: Soporte SAP" })).toBeInTheDocument();
  pintar({ idExterno: null });
  expect(screen.getAllByRole("heading")).toHaveLength(1);
});
