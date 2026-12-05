/**
 * La réplica inerte del alta de organización conserva lo escrito antes de
 * hidratar.
 *
 * El campo llega en el HTML del servidor y se puede escribir en él antes de
 * que React lo hidrate. React no toca ese valor al hidratar, pero el estado de
 * la réplica seguía vacío y el siguiente render imponía `value=""`: el texto
 * desaparecía (0 de 5 cargas lo conservaban con los JS retrasados). El foco
 * tampoco llegaba al estado, así que el formulario real nacía vacío y sin él.
 */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, waitFor, within } from "@testing-library/react";

vi.mock("@/lib/al-quedar-ocioso", () => ({ alQuedarOcioso: () => () => {} }));
// El formulario real pide un QueryClient y no hace falta: basta ver con qué
// lo monta la réplica.
vi.mock("../crear-organizacion-form", () => ({
  CrearOrganizacionForm: ({ nombreInicial, enfocar }: { nombreInicial?: string; enfocar?: boolean }) => (
    <output data-testid="formulario-real" data-nombre={nombreInicial} data-enfocar={String(enfocar)} />
  ),
}));

import { CrearOrganizacion } from "../crear-organizacion";

let raiz: ReturnType<typeof hydrateRoot> | undefined;
let contenedor: HTMLDivElement;

/** HTML del servidor con `texto` escrito en el campo antes de hidratar. */
function servidorConTexto(texto: string, { enfocado }: { enfocado: boolean }): HTMLInputElement {
  contenedor = document.createElement("div");
  contenedor.innerHTML = renderToString(<CrearOrganizacion />);
  document.body.appendChild(contenedor);
  const campo = within(contenedor).getByLabelText("Nombre de la organización") as HTMLInputElement;
  if (enfocado) campo.focus();
  campo.value = texto;
  return campo;
}

async function hidratar(erroresRecuperables: () => void) {
  await act(async () => {
    raiz = hydrateRoot(contenedor, <CrearOrganizacion />, { onRecoverableError: erroresRecuperables });
  });
}

afterEach(async () => {
  await act(async () => {
    raiz?.unmount();
  });
  raiz = undefined;
  contenedor.remove();
});

describe("CrearOrganizacion — escrito antes de hidratar", () => {
  it("el texto sobrevive al primer render después de hidratar", async () => {
    const campo = servidorConTexto("Equipo comercial", { enfocado: false });
    const erroresRecuperables = vi.fn();
    await hidratar(erroresRecuperables);
    // El render que antes lo borraba: el de cualquier padre después de hidratar.
    await act(async () => {
      raiz?.render(<CrearOrganizacion />);
    });

    expect(erroresRecuperables).not.toHaveBeenCalled();
    expect(campo).toHaveValue("Equipo comercial");
    expect(within(contenedor).getByRole("button", { name: /Crear organización/ })).toBeEnabled();
  });

  it("con el foco en el campo, el formulario real nace con el texto y el foco", async () => {
    servidorConTexto("Equipo comercial", { enfocado: true });
    await hidratar(vi.fn());

    const formulario = await waitFor(() => within(contenedor).getByTestId("formulario-real"));
    expect(formulario).toHaveAttribute("data-nombre", "Equipo comercial");
    expect(formulario).toHaveAttribute("data-enfocar", "true");
  });
});
