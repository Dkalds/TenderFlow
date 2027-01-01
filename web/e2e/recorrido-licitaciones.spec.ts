// Recorre CU-02 de docs/casos-de-uso.md: filtrar la lista y volver con «Atrás».
// El historial del navegador no existe en jsdom, y `nuqs` lee y escribe en él.
import { expect, test } from "@playwright/test";

test("«Atrás» quita el filtro que se acaba de escribir, sin salir de la lista", async ({ page }) => {
  await page.goto("/detalle");
  const titular = page.getByRole("heading", { level: 1 });
  await expect(titular).toHaveText(/^\d+ licitaciones abiertas$/, { timeout: 20_000 });
  const campo = page.getByRole("searchbox", { name: "Filtrar escribiendo" });
  await campo.fill("más de 100 mil");
  await campo.press("Enter");
  await expect(page).toHaveURL(/importe_min=100000/);
  await expect(titular).toContainText("100 mil");

  await page.goBack();
  await expect(page).toHaveURL(/\/detalle$/);
  await expect(titular).toHaveText(/^\d+ licitaciones abiertas$/);
});

test("de las abiertas se pasa a las cerradas con los filtros puestos, y «Atrás» devuelve las abiertas", async ({
  page,
}) => {
  await page.goto("/detalle?importe_min=1000");
  const titular = page.getByRole("heading", { level: 1 });
  await expect(titular).toHaveText(/^\d+ licitaciones abiertas de 1000\s€ o más$/, { timeout: 20_000 });
  await page.getByRole("button", { name: "Cerradas", exact: true }).click();
  await expect(titular).toHaveText(/^\d+ licitaciones cerradas de 1000\s€ o más$/);
  await expect(page).toHaveURL(/importe_min=1000&plazo=cerradas/);
  await page.reload();
  await expect(titular).toHaveText(/^\d+ licitaciones cerradas de 1000\s€ o más$/, { timeout: 20_000 });

  await page.goBack();
  await expect(page).toHaveURL(/\/detalle\?importe_min=1000$/);
  await expect(titular).toHaveText(/^\d+ licitaciones abiertas de 1000\s€ o más$/);
});

test.describe("en el móvil", () => {
  test.use({ viewport: { width: 375, height: 812 }, hasTouch: true });

  test("«Atrás» cierra la hoja con lo filtrado puesto, y otra vez lo quita", async ({ page }) => {
    await page.goto("/detalle");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^\d+ licitaciones abiertas/, { timeout: 20_000 });
    const hoja = page.getByRole("dialog");
    await page.getByRole("button", { name: "Filtros", exact: true }).click();
    await hoja.getByRole("button", { name: /^Comunidad/ }).click();
    await hoja.getByRole("checkbox").first().click();
    await expect(page).toHaveURL(/ccaa=/);

    await page.goBack();
    await expect(hoja).toBeHidden();
    await expect(page).toHaveURL(/ccaa=/);
    await expect(page.getByRole("button", { name: "Filtros (1)" })).toBeVisible();

    await page.goBack();
    await expect(page).toHaveURL(/\/detalle$/);
    await expect(page.getByRole("button", { name: "Filtros", exact: true })).toBeVisible();
  });
});
