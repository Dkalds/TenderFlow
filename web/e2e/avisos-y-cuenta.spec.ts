// Recorre CU-19 de docs/casos-de-uso.md.
import { expect, test } from "@playwright/test";
import { test as testConCuentaNueva } from "./cuenta-desechable";

/**
 * Avisos y Mi cuenta, las dos pestañas de Mi perfil que se guardan solas.
 *
 * El criterio de aceptación es literal: **cambiar una preferencia y verla
 * persistida tras recargar**. Recargar es la mitad que importa: un `PUT` que
 * devuelve 200 y no escribe deja la pantalla correcta hasta que alguien vuelve,
 * y ese es exactamente el fallo que un test sin recarga no ve.
 */

test.describe("Mi perfil: Avisos y Mi cuenta", () => {
  test("los enlaces de cuando Ajustes era una pantalla llevan a su sitio en Mi perfil", async ({ page }) => {
    for (const [vieja, pestana, marca] of [
      ["", "Mi cuenta", "Cómo entras"],
      ["?vista=cuenta", "Mi cuenta", "Cómo entras"],
      ["?vista=seguridad", "Mi cuenta", "Cómo entras"],
      ["?vista=notificaciones", "Avisos", "Lo nuevo que es para ti"],
      ["?vista=claves", "Mi cuenta", "Conexiones"],
      ["?vista=privacidad", "Mi cuenta", "Tus datos"],
    ] as const) {
      await page.goto(`/ajustes${vieja}`);
      await expect(page, `/ajustes${vieja}`).toHaveURL(/\/mi-perfil/);
      await expect(page.getByRole("tab", { name: pestana })).toHaveAttribute("aria-selected", "true", {
        timeout: 20_000,
      });
      await expect(page.getByRole("heading", { name: marca })).toBeVisible({ timeout: 20_000 });
    }
  });

  // Con cuenta desechable: en un reintento, la de demo ya tendría «Ninguna»
  // puesto, volver a elegirlo no manda ningún PUT y la espera se agotaría.
  testConCuentaNueva("un aviso cambiado y un día del resumen siguen ahí tras recargar", async ({ page }) => {
    await page.goto("/mi-perfil?vista=avisos");
    const ninguna = page.getByRole("radiogroup", { name: "Al momento" }).getByRole("radio", { name: "Ninguna" });
    const jueves = page.getByRole("group", { name: "Días del resumen" }).getByRole("button", { name: "Jueves" });
    await expect(ninguna).toBeAttached({ timeout: 20_000 });
    const antes = await jueves.getAttribute("aria-pressed");

    // Cada control se guarda al tocarlo: sin esperar la respuesta, la recarga
    // podría cortar el guardado.
    const guardado = (ruta: RegExp) =>
      page.waitForResponse((r) => ruta.test(new URL(r.url()).pathname) && r.request().method() === "PUT");

    // `check()` mira el estado una vez, nada más pulsar, y el radio lo pinta React
    // un instante después (`onMutate` en `use-ajustes.ts`): fallaba según la máquina.
    const [preferencia] = await Promise.all([
      guardado(/\/me\/notification-preferences$/),
      ninguna.click({ force: true }),
    ]);
    expect(preferencia.ok()).toBe(true);
    await expect(ninguna).toBeChecked();
    const [entrega] = await Promise.all([guardado(/\/me\/notification-preferences\/entrega$/), jueves.click()]);
    expect(entrega.ok()).toBe(true);

    await page.reload();
    await expect(ninguna).toBeChecked({ timeout: 20_000 });
    await expect(jueves).toHaveAttribute("aria-pressed", antes === "true" ? "false" : "true");
  });

  test("la sesión actual sale marcada, y no se puede cerrar", async ({ page }) => {
    // Cerrarla desde aquí sería un logout disfrazado de gestión, y ese botón ya
    // está en el menú de usuario donde la gente lo espera.
    await page.goto("/ajustes?vista=sesiones");
    const actual = page.getByRole("listitem").filter({ hasText: "Esta sesión" });
    await expect(actual).toBeVisible({ timeout: 20_000 });
    await expect(actual.getByRole("button")).toHaveCount(0);
  });
});
