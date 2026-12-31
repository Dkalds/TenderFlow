import { expect, type Locator, type Page } from "@playwright/test";

/**
 * Deja seleccionada la fila del Radar cuyo título es *titulo* y la devuelve.
 *
 * Las acciones de una fila inactiva son `inert` y, en la tabla,
 * `pointer-events-none`: «Ver ficha», «Seguir» o «Descartar» no están en el árbol
 * de accesibilidad hasta que la fila es la activa.
 *
 * La fila se localiza por `[data-active]`, que en esta pantalla solo lo lleva
 * `radar-fila.tsx`: el título también está en el inspector de la derecha, y un
 * `getByText` a secas se iría allí en cuanto hay fila activa.
 */
export async function seleccionarFilaDelRadar(page: Page, titulo: string): Promise<Locator> {
  const fila = filaDelRadar(page, titulo);
  await expect(fila, `la fila «${titulo}» no aparece en el Radar`).toBeVisible({
    timeout: 20_000,
  });
  await fila.getByRole("button", { name: `Seleccionar ${titulo}` }).click();
  await expect(fila).toHaveAttribute("data-active", "true");
  return fila;
}

/** El botón que crea la oportunidad de la fila activa: desde `xl` solo está en el inspector. */
export function abrirOportunidadDelInspector(page: Page): Locator {
  return page
    .locator('[data-slot="radar-inspector-acciones"]')
    .getByRole("button", { name: "Abrir oportunidad", exact: true });
}

/** La fila de *titulo* en la bandeja que esté a la vista, exista o no. */
export function filaDelRadar(page: Page, titulo: string): Locator {
  return page.locator("[data-active]").filter({ hasText: titulo });
}
