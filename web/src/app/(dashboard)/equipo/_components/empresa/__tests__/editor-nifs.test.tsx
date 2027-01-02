/** Los NIF de la organización: cómo se escriben, qué se dice del que no vale y qué se pide para reconocerla. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { escrituras, respuesta, servir } from "@/test/respuesta-api";
import { EditorNifs } from "../editor-nifs";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const NIF = "B12345674"; // pragma: allowlist secret
const OTRO = "A87654321"; // pragma: allowlist secret
const fila = (cambios: object = {}) => ({
  id: 1,
  nif: NIF,
  razon_social: null,
  principal: true,
  empresa_id: null,
  ...cambios,
});

/** El editor con esos NIF guardados; `rechazo` es el 422 con el que contesta al guardar. */
function pintar(nifs: object[], rechazo = "") {
  const api = servir((_url, metodo) =>
    metodo === "GET" ? { organization_id: 7, nifs } : respuesta(422, { detail: rechazo }),
  );
  render(<EditorNifs organizationId={7} canManage onGuardado={vi.fn()} />, { wrapper: conProveedores() });
  return api;
}
const nifs = () => screen.getAllByLabelText("NIF / CIF");
const escribir = (campo: HTMLElement, value: string) => fireEvent.change(campo, { target: { value } });

it.each([
  ["sin razón social y sin ficha, sí", null, null, 1],
  ["con razón social, no", "Acme SL", null, 0],
  ["sin razón social y con una ficha enlazada, también", null, 9, 1],
  ["con razón social y ficha, no", "Acme SL", 9, 0],
])("pide la razón social para reconocer la empresa: %s", async (_caso, razon_social, empresa_id, veces) => {
  pintar([fila({ razon_social, empresa_id })]);

  expect(await screen.findByLabelText("NIF / CIF")).toHaveValue(NIF);
  expect(screen.queryAllByText(/Añade la razón social/)).toHaveLength(veces);
});

it("sin ninguno declarado se abre para escribir el primero, y no hay nada que guardar todavía", async () => {
  pintar([]);
  await waitFor(() => expect(screen.getByLabelText("NIF / CIF")).toHaveFocus());
  expect(screen.queryByRole("button", { name: "Guardar" })).not.toBeInTheDocument();
});

it("«Añadir NIF» lleva el foco a la fila nueva", async () => {
  pintar([fila()]);
  fireEvent.click(await screen.findByRole("button", { name: "Añadir NIF" }));
  await waitFor(() => expect(nifs()[1]).toHaveFocus());
});

it("el NIF que la API rechaza se dice en su fila, y se va al corregirlo", async () => {
  const motivo = `NIF no válido: '${OTRO}'.`;
  pintar([fila()], motivo);
  fireEvent.click(await screen.findByRole("button", { name: "Añadir NIF" }));
  escribir(nifs()[1], OTRO);
  fireEvent.click(screen.getByRole("button", { name: "Guardar" }));

  await waitFor(() => expect(nifs()[1]).toHaveAccessibleDescription(motivo));
  expect(nifs()[1]).toBeInvalid();
  expect(nifs()[1]).toHaveFocus();
  expect(nifs()[0]).toBeValid();
  escribir(nifs()[1], NIF);
  expect(screen.queryByText(motivo)).not.toBeInTheDocument();
});

it.each([
  ["una razón social sin NIF no se pierde al guardar", "Razón social", "Acme Cloud SL"],
  ["un NIF a medias no se manda", "NIF / CIF", "B12"],
])("%s: se pide el que falta en su fila", async (_caso, campo, valor) => {
  const api = pintar([fila()]);
  fireEvent.click(await screen.findByRole("button", { name: "Añadir NIF" }));
  escribir(screen.getAllByLabelText(campo)[1], valor);
  fireEvent.click(screen.getByRole("button", { name: "Guardar" }));

  expect(nifs()[1]).toHaveAccessibleDescription("Escribe el NIF completo de esta empresa o quita la fila.");
  expect(escrituras(api)).toEqual([]);
});
