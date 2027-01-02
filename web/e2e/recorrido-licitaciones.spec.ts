// Recorre CU-02 de docs/casos-de-uso.md: filtrar la lista y volver con «Atrás».
// El historial del navegador no existe en jsdom, y `nuqs` lee y escribe en él.
import { expect, test } from "./base";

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

// El titular dice los filtros: si pasara de dos líneas, cada uno que se pone bajaría la tabla.
for (const ancho of [768, 1280]) {
  test(`a ${ancho} px, poner filtros no mueve la tabla`, async ({ page }) => {
    await page.setViewportSize({ width: ancho, height: 800 });
    const debajo = page.getByRole("searchbox", { name: "Filtrar escribiendo" });
    const alto = async (consulta: string, dice: RegExp) => {
      await page.goto(`/detalle${consulta}`);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(dice, { timeout: 20_000 });
      await page.evaluate(() => document.fonts.ready);
      return (await debajo.boundingBox())!.y;
    };
    const deSiempre = await alto("", /^\d+ licitaciones abiertas$/);
    expect(await alto("?tecnologia=SAP&ccaa=Madrid", /SAP.*Madrid/)).toBe(deSiempre);
    expect(
      await alto("?tecnologia=SAP&ccaa=Madrid&importe_min=100000&score_min=60&cierre_hasta=2099-01-01", /y \d más$/),
    ).toBe(deSiempre);
  });
}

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
