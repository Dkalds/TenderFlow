// Recorre CU-02 de docs/casos-de-uso.md.
import { test, expect } from "./base";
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
  const fichaPedida = page.waitForResponse((r) => r.url().endsWith(`/api/v1/licitaciones/${ID_INEXISTENTE}`));
  await page.goto(`/detalle?lic=${ID_INEXISTENTE}`);

  await expect(page).toHaveURL(new RegExp(`lic=${ID_INEXISTENTE}`));
  await expect(page.getByRole("row").filter({ hasText: SEED_LICITACION.titulo })).toBeVisible({ timeout: 20000 });
  expect((await fichaPedida).status()).toBe(404);
  // Deja acabar lo que salga tras ese 404: un error suyo también cuenta (`base.ts`).
  await page.waitForLoadState("networkidle");
  // El panel habla de la pedida: otro título sería señal de que ignora el parámetro y
  // muestra la primera fila que encuentre.
  const ficha = page.getByRole("complementary", { name: "Ficha de la licitación" });
  await expect(ficha.getByRole("alert")).toContainText("No se pudo cargar la licitación");
  await expect(ficha.getByRole("heading")).toHaveText([ID_INEXISTENTE]);
});
