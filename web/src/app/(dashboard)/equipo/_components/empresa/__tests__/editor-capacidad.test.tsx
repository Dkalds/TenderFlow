/** CU-30 — cada familia de lo que se acredita se guarda sola, y un importe que no se entiende no pisa nada. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, servir } from "@/test/respuesta-api";
import { EditorCapacidad } from "../editor-capacidad";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const GUARDADO = {
  organization_id: 7,
  certificaciones: [
    { nombre: "ISO 27001", tipo: "certificacion_tecnica", ambito: "company", vigente_hasta: null, emisor: null },
  ],
  facturacion: [
    { ejercicio: 2025, importe_eur: 2_000_000 },
    { ejercicio: 2024, importe_eur: 0 },
  ],
  referencias: [],
  perfiles_equipo: [],
};

const onGuardado = vi.fn();
let fetchMock: ReturnType<typeof servir>;
const puts = () => cuerpos(fetchMock, "PUT");
const guardar = () => fireEvent.click(screen.getByRole("button", { name: "Guardar" }));

beforeEach(() => {
  vi.clearAllMocks();
  fetchMock = servir(() => GUARDADO);
  render(<EditorCapacidad organizationId={7} familia="facturacion" onGuardado={onGuardado} />, {
    wrapper: conProveedores(),
  });
});

it("con un importe ilegible no guarda, lo dice y lleva el foco al campo", async () => {
  const [importe] = await screen.findAllByLabelText("Importe (€)");
  fireEvent.change(importe, { target: { value: "1 200 000 euros" } });
  guardar();

  expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("no se entiende"));
  expect(importe).toHaveFocus();
  expect(puts()).toHaveLength(0);

  fireEvent.change(importe, { target: { value: "1.200.000" } });
  guardar();
  await waitFor(() => expect(onGuardado).toHaveBeenCalled());
  expect(puts()).toHaveLength(1);
  expect(puts()[0]).toHaveProperty("facturacion.0", { ejercicio: 2025, importe_eur: 1_200_000 });
  // El `PUT` manda el perfil entero: lo de las otras familias tiene que ir.
  expect(puts()[0]).toHaveProperty("certificaciones.0.nombre", "ISO 27001");
});

it("al quitar una fila, la siguiente no hereda el texto ilegible", async () => {
  const [importe] = await screen.findAllByLabelText("Importe (€)");
  fireEvent.change(importe, { target: { value: "ilegible" } });
  fireEvent.click(screen.getByRole("button", { name: "Quitar fila 1 de facturación" }));

  expect(screen.getByLabelText("Ejercicio")).toHaveValue(2024);
  expect(screen.getByLabelText("Importe (€)")).toHaveValue("");
});
