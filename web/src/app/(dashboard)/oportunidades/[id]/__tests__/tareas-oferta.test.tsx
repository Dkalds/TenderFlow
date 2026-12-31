/** `#tareas-oferta`: el enlace de la carga del equipo abre el bloque y lleva hasta él. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { llevarA } from "@/lib/llevar-a";

vi.mock("@/lib/llevar-a", () => ({ llevarA: vi.fn() }));
vi.mock("@/hooks/use-organization", () => ({ useRolActivo: () => "member" }));
vi.mock("@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-tareas", () => ({
  AgendaTareas: () => <p>lista de tareas</p>,
}));

import { TareasOferta } from "../_components/tareas-oferta";

/** Avisa a los observadores que siguen puestos, como hace el navegador al cambiar el alto. */
const observadores = new Set<() => void>();
const cambiaElAlto = () => observadores.forEach((avisar) => avisar());

beforeEach(() => {
  observadores.clear();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private readonly avisar: () => void) {}
      observe() {
        observadores.add(this.avisar);
      }
      disconnect() {
        observadores.delete(this.avisar);
      }
    },
  );
});

afterEach(() => {
  window.location.hash = "";
});

const montar = () =>
  render(
    <div role="tabpanel">
      <TareasOferta pursuitId={9} organizationId={7} />
    </div>,
  );

it("con el ancla se abre y lleva hasta él mientras carga lo de encima, hasta que la persona toca algo", () => {
  window.location.hash = "#tareas-oferta";
  montar();
  expect(screen.getByText("lista de tareas")).toBeInTheDocument();

  cambiaElAlto();
  cambiaElAlto();
  expect(vi.mocked(llevarA).mock.calls).toEqual([["tareas-oferta"], ["tareas-oferta"]]);

  fireEvent.wheel(window);
  cambiaElAlto();
  expect(llevarA).toHaveBeenCalledTimes(2);
});

it("sin el ancla va plegado y no mueve la página", () => {
  montar();
  expect(screen.queryByText("lista de tareas")).not.toBeInTheDocument();
  cambiaElAlto();
  expect(llevarA).not.toHaveBeenCalled();
});
