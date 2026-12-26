// Recorre CU-19 de docs/casos-de-uso.md.
import { expect, test } from "@playwright/test";

/**
 * Ajustes — el espacio que C7.5 creó sobre lo que C2 dejó en el backend: tu
 * cuenta, cómo entras, qué te avisa, tus claves y tus datos.
 *
 * El criterio de aceptación del ítem es literal: **cambiar una preferencia y
 * verla persistida tras recargar**. Recargar es la mitad que importa — un
 * `PUT` que devuelve 200 y no escribe deja la pantalla correcta hasta que
 * alguien vuelve, y ese es exactamente el fallo que un test sin recarga no ve.
 */

test.describe("Ajustes", () => {
  test("la ruta heredada /mi-cuenta lleva a su vista dentro del espacio", async ({ page }) => {
    // Consolidar no elimina: el enlace guardado de alguien tiene que seguir
    // funcionando, y acabar donde ahora vive el contenido.
    await page.goto("/mi-cuenta");
    await expect(page).toHaveURL(/\/ajustes\?vista=privacidad/);
    await expect(page.getByRole("button", { name: /Descargar mis datos/ })).toBeVisible({
      timeout: 20_000,
    });
  });

  test("las cinco vistas del espacio se abren", async ({ page }) => {
    await page.goto("/ajustes");
    await expect(page.locator("main#main-content")).toBeVisible({ timeout: 20_000 });

    for (const [vista, marca] of [
      ["cuenta", /Quién eres/],
      ["seguridad", /Verificación en dos pasos/],
      ["notificaciones", /Qué avisos quieres recibir/],
      ["claves", /Nueva clave/],
      ["privacidad", /Descargar mis datos/],
    ] as const) {
      await page.goto(`/ajustes?vista=${vista}`);
      await expect(page.getByText(marca).first()).toBeVisible({ timeout: 20_000 });
    }
  });

  test("una preferencia cambiada sigue ahí tras recargar", async ({ page }) => {
    await page.goto("/ajustes?vista=notificaciones");

    // El primer desplegable: el correo del primer aviso que lo tiene. No se
    // busca por un `tipo` concreto porque el catálogo lo sirve el backend y
    // fijarlo aquí duplicaría la lista que ADR-014 saca de la UI a propósito.
    const selector = page.getByRole("combobox").first();
    await expect(selector).toBeVisible({ timeout: 20_000 });

    // El control cambia al pulsarlo: sin esperar la respuesta, la recarga
    // podría cortar el guardado.
    const guardado = page.waitForResponse(
      (r) => r.url().includes("/me/notification-preferences") && r.request().method() === "PUT",
    );
    await selector.click();
    await page.getByRole("option", { name: "No avisar" }).click();
    await expect(selector).toContainText("No avisar");
    expect((await guardado).ok()).toBe(true);

    await page.reload();
    const trasRecargar = page.getByRole("combobox").first();
    await expect(trasRecargar).toContainText("No avisar", { timeout: 20_000 });
  });

  test("el enlace viejo a Sesiones abre Seguridad, y la sesión actual no se puede cerrar", async ({ page }) => {
    // Cerrarla desde aquí sería un logout disfrazado de gestión, y ese botón ya
    // está en el menú de usuario donde la gente lo espera.
    await page.goto("/ajustes?vista=sesiones");
    const actual = page.getByRole("listitem").filter({ hasText: "Esta sesión" });
    await expect(actual).toBeVisible({ timeout: 20_000 });
    await expect(actual.getByRole("button")).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "Seguridad" })).toHaveAttribute("aria-selected", "true");
  });
});
