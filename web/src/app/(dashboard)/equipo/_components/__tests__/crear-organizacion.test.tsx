/**
 * La réplica inerte del alta de organización conserva lo escrito antes de
 * hidratar. React no toca ese valor al hidratar, pero si el estado de la
 * réplica no lo recoge, el siguiente render impone `value=""` y lo borra.
 */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, within } from "@testing-library/react";

vi.mock("@/lib/al-quedar-ocioso", () => ({ alQuedarOcioso: () => () => {} }));
// Basta ver con qué monta la réplica el formulario real.
vi.mock("../crear-organizacion-form", () => ({
  CrearOrganizacionForm: ({ nombreInicial, enfocar }: { nombreInicial?: string; enfocar?: boolean }) => (
    <output data-testid="formulario-real" data-nombre={nombreInicial} data-enfocar={String(enfocar)} />
  ),
}));

import { CrearOrganizacion } from "../crear-organizacion";

let raiz: ReturnType<typeof hydrateRoot>;
let contenedor: HTMLDivElement;

/** Hidrata el HTML del servidor con «Equipo comercial» ya escrito en el campo. */
async function hidratarConTexto({ enfocado }: { enfocado: boolean }) {
  contenedor = document.createElement("div");
  contenedor.innerHTML = renderToString(<CrearOrganizacion />);
  document.body.appendChild(contenedor);
  const campo = within(contenedor).getByLabelText<HTMLInputElement>("Nombre de la organización");
  if (enfocado) campo.focus();
  campo.value = "Equipo comercial";
  const erroresRecuperables = vi.fn();
  await act(async () => {
    raiz = hydrateRoot(contenedor, <CrearOrganizacion />, { onRecoverableError: erroresRecuperables });
  });
  expect(erroresRecuperables).not.toHaveBeenCalled();
  return campo;
}

afterEach(async () => {
  await act(async () => {
    raiz.unmount();
  });
  contenedor.remove();
});

describe("CrearOrganizacion — escrito antes de hidratar", () => {
  it("el texto sobrevive al primer render después de hidratar", async () => {
    const campo = await hidratarConTexto({ enfocado: false });
    // El render que lo borraría: el de cualquier padre después de hidratar.
    await act(async () => {
      raiz.render(<CrearOrganizacion />);
    });

    expect(campo).toHaveValue("Equipo comercial");
    expect(within(contenedor).getByRole("button", { name: /Crear organización/ })).toBeEnabled();
  });

  it("con el foco en el campo, el formulario real nace con el texto y el foco", async () => {
    await hidratarConTexto({ enfocado: true });

    const formulario = await within(contenedor).findByTestId("formulario-real");
    expect(formulario).toHaveAttribute("data-nombre", "Equipo comercial");
    expect(formulario).toHaveAttribute("data-enfocar", "true");
  });
});
