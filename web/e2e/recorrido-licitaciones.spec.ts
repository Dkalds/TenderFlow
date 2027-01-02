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

test("tras «Atrás», las columnas que se eligen se siguen recordando", async ({ page }) => {
  const columna = (nombre: string) => page.getByRole("button", { name: `Menú de ${nombre}` });
  const ocultar = async (nombre: string) => {
    await columna(nombre).click();
    const menu = page.getByRole("dialog", { name: `Columna ${nombre}` });
    await menu.getByRole("button", { name: "Ocultar la columna" }).click();
    await expect(columna(nombre)).toBeHidden();
  };
  await page.goto("/detalle");
  await expect(columna("Tecnología")).toBeVisible({ timeout: 20_000 });
  await ocultar("Tecnología");
  await page.getByRole("button", { name: /^De 1 M € o más/ }).click();
  await expect(page).toHaveURL(/importe_min=1000000/);
  await ocultar("Importe");
  await page.goBack();
  await expect(columna("Importe")).toBeVisible();
  // Las de las abiertas no se van con las cerradas.
  await page.getByRole("button", { name: "Cerradas", exact: true }).click();
  await expect(columna("Adjudicatario")).toBeVisible();
  await page.goBack();
  await expect(columna("Comunidad")).toBeVisible();
  await ocultar("Comunidad");

  await page.goto("/detalle");
  await expect(columna("Importe")).toBeVisible({ timeout: 20_000 });
  await expect(columna("Tecnología")).toBeHidden();
  await expect(columna("Comunidad")).toBeHidden();
});

test("en una tableta los mandos dicen su nombre, también el que no se puede pulsar", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/detalle?importe_min=999999999999");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^0 licitaciones/, { timeout: 20_000 });
  const exportar = page.getByRole("button", { name: "Exportar la lista" });
  await expect(exportar).toBeDisabled();
  const { x, y } = (await exportar.boundingBox())!;
  await page.mouse.move(x + 10, y + 10);
  await expect(page.getByRole("tooltip")).toHaveText("Exportar");
});

// El titular dice los filtros y «Quitar todos» aparece con el primero: si algo saltara de línea, la tabla bajaría.
for (const ancho of [768, 1130, 1280]) {
  test(`a ${ancho} px, poner filtros no mueve la tabla`, async ({ page }) => {
    await page.setViewportSize({ width: ancho, height: 800 });
    const alto = async (consulta: string, dice: RegExp) => {
      await page.goto(`/detalle${consulta}`);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(dice, { timeout: 20_000 });
      await page.evaluate(() => document.fonts.ready);
      return (await page.getByRole("table").boundingBox())!.y;
    };
    const deSiempre = await alto("", /^\d+ licitaciones abiertas$/);
    expect(await alto("?tecnologia=SAP&ccaa=Madrid", /SAP.*Madrid/)).toBe(deSiempre);
    // Acaba en «y 2 más» o en «con Score de 60 o más», según lo que quepa.
    expect(
      await alto("?tecnologia=SAP&ccaa=Madrid&importe_min=100000&score_min=60&cierre_hasta=2099-01-01", /SAP.* más$/),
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
