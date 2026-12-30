/** Plantilla de tareas en Equipo → Organización: solo se guarda lo que ha cambiado. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { escrituras, servir } from "@/test/respuesta-api";
import { PlantillaTareasCard } from "../plantilla-tareas-card";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

it("«Guardar plantilla» espera a que haya cambios, y vuelve a apagarse al deshacerlos y al guardar", async () => {
  const api = servir((_url, metodo, init) => ({
    organization_id: 7,
    tareas: [{ titulo: "Revisión legal", dias_antes_limite: 5 }],
    puede_editar: true,
    max_tareas: 20,
    ...(metodo === "PUT" && JSON.parse(String(init?.body))),
  }));
  render(<PlantillaTareasCard organizationId={7} />, { wrapper: conProveedores() });
  const guardar = () => screen.getByRole("button", { name: /Guardar plantilla/ });
  const escribir = (value: string) => fireEvent.change(screen.getByLabelText("Tarea 1"), { target: { value } });

  await screen.findByLabelText("Tarea 1");
  expect(guardar()).toBeDisabled();
  escribir("Revisión jurídica");
  expect(guardar()).toBeEnabled();
  escribir("Revisión legal");
  expect(guardar()).toBeDisabled();

  escribir("Revisión jurídica");
  fireEvent.click(guardar());
  await waitFor(() => expect(guardar()).toBeDisabled());
  expect(screen.getByLabelText("Tarea 1")).toHaveValue("Revisión jurídica");
  expect(escrituras(api)).toEqual([
    [
      "PUT",
      "/api/v1/organizations/7/plantilla-tareas",
      { tareas: [{ titulo: "Revisión jurídica", dias_antes_limite: 5 }] },
    ],
  ]);
});
