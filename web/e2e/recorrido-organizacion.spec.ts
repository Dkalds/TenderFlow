import { PRESUPUESTO_RECORRIDO_MS, escribirPorApi, expect, formarEquipo, test } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * Traspasar una organización, salir de ella y borrarla, cada cosa quien puede.
 *
 * Nada de esto se deshace, y lo que se ofrece depende del rol, que cambia a mitad
 * del recorrido: con la caché del navegador vieja, la pantalla seguiría ofreciendo
 * borrar a quien ya no es propietario. Lo que se borra por dentro lo cubre la API
 * (`tests/test_escenario_cuenta_y_acceso.py`).
 */

const EQUIPO = "Equipo CU-26";

test("la dueña traspasa la organización y sale, y la nueva dueña la borra escribiendo su nombre", async ({
  page,
  browser,
  companera,
}) => {
  // CU-26
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS * 2);
  const equipo = await formarEquipo(page.request, companera, EQUIPO);
  await escribirPorApi(page.request, "POST", "/pursuits", {
    licitacion_id: SEED_LICITACION.radarId,
    organization_id: equipo,
  });

  // ── Siendo suya no puede salir: se le dice por qué, y traspasa ───────────
  await page.goto("/equipo");
  const suya = page.getByRole("region", { name: EQUIPO });
  await expect(suya.getByText("traspasa la propiedad antes de salir")).toBeVisible();
  const salir = suya.getByRole("button", { name: `Salir de ${EQUIPO}…` });
  await expect(salir).toHaveCount(0);
  await suya.getByRole("button", { name: "Traspasar la propiedad" }).click();
  await suya.getByLabel("Nuevo propietario").selectOption(String(companera.userId));
  await suya.getByRole("button", { name: "Traspasar…" }).click();
  await page
    .getByRole("dialog", { name: `¿Traspasar ${EQUIPO}?` })
    .getByRole("button", { name: "Traspasar la propiedad" })
    .click();

  // ── Ya no la puede borrar; ahora sí, salir, y deja de verla ──────────────
  await expect(salir).toBeVisible();
  await expect(suya.getByRole("button", { name: "Borrar la organización…" })).toHaveCount(0);
  await salir.click();
  await page
    .getByRole("dialog", { name: `¿Salir de ${EQUIPO}?` })
    .getByRole("button", { name: "Salir", exact: true })
    .click();
  await expect(page.getByText(`Has salido de ${EQUIPO}`)).toBeVisible();
  await page.reload();
  const activa = page.getByRole("combobox", { name: "Organización activa" });
  await expect(activa).toContainText("Propietario");
  await expect(activa).not.toContainText(EQUIPO);

  // ── La nueva dueña la borra, sabiendo lo que se lleva ────────────────────
  const navegadorDeBea = await browser.newContext({ storageState: companera.estado });
  try {
    const bea = await navegadorDeBea.newPage();
    await bea.goto("/equipo");
    await bea.getByRole("region", { name: EQUIPO }).getByRole("button", { name: "Borrar la organización…" }).click();
    const dialogo = bea.getByRole("dialog", { name: `¿Borrar ${EQUIPO}?` });
    await expect(dialogo.getByRole("list", { name: "Lo que se borra" })).toContainText("1 oportunidad");
    await expect(dialogo.getByText("Solo tú pierdes el acceso")).toBeVisible();
    const borrar = dialogo.getByRole("button", { name: "Borrar definitivamente" });
    await dialogo.getByRole("textbox").fill("Equipo");
    await expect(borrar).toBeDisabled();
    await dialogo.getByRole("textbox").fill(EQUIPO);
    await borrar.click();

    await expect(bea.getByText(`${EQUIPO} se ha borrado`)).toBeVisible();
    await bea.reload();
    const activaDeBea = bea.getByRole("combobox", { name: "Organización activa" });
    await expect(activaDeBea).toContainText("Propietario");
    await expect(activaDeBea).not.toContainText(EQUIPO);
  } finally {
    await navegadorDeBea.close();
  }
});
