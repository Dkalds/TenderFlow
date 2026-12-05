/**
 * La réplica inerte del alta de organización conserva lo escrito antes de
 * hidratar.
 *
 * El campo llega en el HTML del servidor y se puede escribir en él antes de
 * que React lo hidrate. React no toca ese valor al hidratar, pero el estado de
 * la réplica seguía vacío y el siguiente render imponía `value=""`: el texto
 * desaparecía (0 de 5 cargas lo conservaban con los JS retrasados).
 */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { act, within } from "@testing-library/react";

vi.mock("@/lib/al-quedar-ocioso", () => ({ alQuedarOcioso: () => () => {} }));

import { CrearOrganizacion } from "../crear-organizacion";

describe("CrearOrganizacion — escrito antes de hidratar", () => {
  it("conserva el texto y el foco tras hidratar y volver a pintar", async () => {
    const contenedor = document.createElement("div");
    contenedor.innerHTML = renderToString(<CrearOrganizacion />);
    document.body.appendChild(contenedor);
    const campo = within(contenedor).getByLabelText("Nombre de la organización") as HTMLInputElement;
    campo.focus();
    campo.value = "Equipo comercial";

    const erroresRecuperables = vi.fn();
    let raiz: ReturnType<typeof hydrateRoot> | undefined;
    await act(async () => {
      raiz = hydrateRoot(contenedor, <CrearOrganizacion />, { onRecoverableError: erroresRecuperables });
    });
    // El render que antes lo borraba: el de cualquier padre después de hidratar.
    await act(async () => {
      raiz?.render(<CrearOrganizacion />);
    });

    expect(erroresRecuperables).not.toHaveBeenCalled();
    expect(campo).toHaveValue("Equipo comercial");
    expect(document.activeElement).toBe(campo);
    expect(within(contenedor).getByRole("button", { name: /Crear organización/ })).toBeEnabled();

    await act(async () => {
      raiz?.unmount();
    });
    contenedor.remove();
  });
});
