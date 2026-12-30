import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { BarraGuardado } from "../_components/barra-guardado";

function renderBarra(sobrescribe: Partial<React.ComponentProps<typeof BarraGuardado>> = {}) {
  const props = {
    dirty: false,
    guardando: false,
    onGuardar: vi.fn(),
    onDescartar: vi.fn(),
    puedeEliminar: true,
    eliminando: false,
    onEliminar: vi.fn(),
    ...sobrescribe,
  };
  render(<BarraGuardado {...props} />);
  return props;
}
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const confirmacion = () => screen.getByRole("group", { name: "Confirmar eliminación del perfil" });

describe("BarraGuardado", () => {
  it("eliminar el perfil pide confirmación, y cancelarla no borra nada", () => {
    const { onEliminar } = renderBarra();

    pulsar("Eliminar perfil");
    expect(confirmacion()).toHaveTextContent(
      /El Radar usará el compartido de tu organización o, si no lo hay, los pesos globales/,
    );
    pulsar("Cancelar");
    pulsar("Eliminar perfil");
    expect(onEliminar).not.toHaveBeenCalled();

    pulsar("Sí, eliminar");
    expect(onEliminar).toHaveBeenCalledTimes(1);
  });

  it("borrar un perfil compartido avisa de que se lo quita al equipo", () => {
    renderBarra({ compartido: true });

    pulsar("Eliminar perfil");
    expect(confirmacion()).toHaveTextContent(
      "¿Eliminar tu perfil? Quien lo usa en tu organización también dejará de tenerlo. El Radar usará otro compartido",
    );
  });

  it("sin perfil propio ni cambios no hay nada que eliminar, guardar ni descartar", () => {
    renderBarra({ puedeEliminar: false });

    expect(screen.queryByRole("button", { name: "Eliminar perfil" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar perfil" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Descartar" })).not.toBeInTheDocument();
    expect(screen.getByText("Sin cambios que guardar.")).toBeInTheDocument();
  });

  it("con cambios lo avisa, deja guardar o descartar y no ofrece eliminar", () => {
    const { onDescartar, onGuardar } = renderBarra({ dirty: true });

    expect(screen.getByRole("status")).toHaveTextContent("Cambios sin guardar");
    // Borrar ahora se llevaría también lo que aún no se ha guardado.
    expect(screen.queryByRole("button", { name: "Eliminar perfil" })).not.toBeInTheDocument();

    pulsar("Descartar");
    expect(onDescartar).toHaveBeenCalledTimes(1);
    pulsar("Guardar perfil");
    expect(onGuardar).toHaveBeenCalledTimes(1);
  });

  it("si lo que hay en pantalla no se puede guardar, dice por qué en vez de ofrecerlo", () => {
    renderBarra({ dirty: true, motivoBloqueo: "Los pesos deben sumar 100 para guardar." });

    expect(screen.getByRole("status")).toHaveTextContent("Los pesos deben sumar 100 para guardar.");
    expect(screen.getByRole("button", { name: "Guardar perfil" })).toBeDisabled();
  });
});
