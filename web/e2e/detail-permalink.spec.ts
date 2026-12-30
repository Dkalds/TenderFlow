// Recorre CU-02 de docs/casos-de-uso.md.
import { test, expect } from "@playwright/test";
import { ID_INEXISTENTE, SEED_LICITACION } from "./fixtures";

/**
 * Permalink del panel de detalle: /detalle?lic=<id_externo>.
 *
 * El test anterior metía su única aserción real dentro de `if (!isOnLogin)`, y
 * como sin sesión todo redirigía al login, esa rama no se ejecutaba nunca:
 * quedaba un filtro de errores de consola que además descartaba 404 y 500.
 * Ahora el deep-link se abre con sesión y contra un id que existe en la BD, así
 * que se puede exigir que el panel muestre esa licitación.
 */

test("un permalink válido abre el detalle con los datos de esa licitación", async ({ page }) => {
  await page.goto(`/detalle?lic=${SEED_LICITACION.id}`);

  // El parámetro sobrevive al montaje (nuqs no lo descarta).
  await expect(page).toHaveURL(new RegExp(`lic=${SEED_LICITACION.id}`));
  // Y el panel corresponde a ESA licitación, no a una cualquiera. Acotado al
  // panel: el mismo título está también en su fila de la tabla.
  const ficha = page.getByRole("complementary", { name: "Ficha de la licitación" });
  await expect(ficha.getByRole("heading", { name: SEED_LICITACION.titulo })).toBeVisible({
    timeout: 20000,
  });
});

test("un permalink inexistente no rompe la página", async ({ page }) => {
  const erroresJs: string[] = [];
  page.on("pageerror", (err) => erroresJs.push(err.message));

  const fichaPedida = page.waitForResponse((r) => r.url().endsWith(`/api/v1/licitaciones/${ID_INEXISTENTE}`));
  await page.goto(`/detalle?lic=${ID_INEXISTENTE}`);

  await expect(page).toHaveURL(new RegExp(`lic=${ID_INEXISTENTE}`));
  // La lista ya está pintada y el 404 de la ficha ya ha llegado: antes de eso,
  // la ausencia del panel se cumpliría sola.
  await expect(page.getByRole("row").filter({ hasText: SEED_LICITACION.titulo })).toBeVisible({ timeout: 20000 });
  expect((await fichaPedida).status()).toBe(404);
  await page.waitForLoadState("networkidle");
  // Un panel abierto sería señal de que ignora el parámetro y muestra la
  // primera fila que encuentre.
  await expect(page.getByRole("complementary", { name: "Ficha de la licitación" })).toHaveCount(0);
  expect(erroresJs).toEqual([]);
});
