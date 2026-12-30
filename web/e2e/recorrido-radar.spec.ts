import type { Page } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";
import { filaDelRadar, seleccionarFilaDelRadar } from "./radar-fila";

/**
 * Descartar una señal del Radar y recuperarla, y leer su ficha con Intro.
 *
 * Con cuenta desechable: el descarte es del usuario, y `navigation.spec.ts`,
 * `critical-workflows.spec.ts` y `responsive.spec.ts` buscan esta misma fila en
 * la bandeja del usuario del seed. Un fallo a medio recorrido la dejaría
 * descartada para todos ellos.
 */

const TITULO = SEED_LICITACION.tituloRadar;
const ID = SEED_LICITACION.radarId;

test("una señal descartada sale de la bandeja, sigue descartada al recargar y se recupera", async ({ page }) => {
  // CU-10
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  await page.goto("/radar");
  const bandejas = page.getByRole("group", { name: "Bandejas" });

  // ── Descartar ────────────────────────────────────────────────────────────
  const fila = await seleccionarFilaDelRadar(page, TITULO);
  const inspector = page.getByRole("region", { name: "Detalle de la señal" });
  await expect(inspector.getByRole("heading", { name: "Siguiente paso" })).toBeVisible();
  const [contraste] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/licitaciones/${ID}/checklist`)),
    inspector.getByRole("button", { name: "Contrastar capacidad y agenda" }).click(),
  ]);
  expect(contraste.ok(), "GET /licitaciones/{id}/checklist").toBe(true);
  await expect(inspector.getByRole("link", { name: /agenda/ })).toBeVisible();
  const [descarte] = await Promise.all([
    page.waitForResponse(
      (candidata) =>
        /\/api\/v1\/radar\/dismissals(\?|$)/.test(candidata.url()) && candidata.request().method() === "POST",
    ),
    fila.getByRole("button", { name: `Descartar ${TITULO}` }).click(),
  ]);
  // El estado, y no solo que la fila se vaya: la pantalla la quita antes de
  // que el servidor conteste, así que un 4xx también la habría hecho
  // desaparecer un instante.
  expect(descarte.ok(), `POST /radar/dismissals devolvió ${descarte.status()}`).toBe(true);
  await expect(filaDelRadar(page, TITULO)).toHaveCount(0);
  await expect(bandejas.getByRole("button", { name: /^Descartadas\s*1$/ })).toBeVisible();

  // ── Sigue descartada al recargar: el descarte es del servidor ────────────
  await page.reload();
  // Primero que la bandeja haya cargado —otra fila del seed está—; si no, la
  // ausencia de la descartada se cumpliría sobre una lista aún vacía.
  await expect(filaDelRadar(page, SEED_LICITACION.titulo)).toBeVisible({ timeout: 20_000 });
  await expect(filaDelRadar(page, TITULO)).toHaveCount(0);
  expect(await descartadas(page)).toContain(ID);

  // Donde sí está es en su bandeja.
  await bandejas.getByRole("button", { name: /^Descartadas\s*1$/ }).click();
  await expect(filaDelRadar(page, TITULO)).toBeVisible();

  // ── Recuperarla ──────────────────────────────────────────────────────────
  // Con el botón de la barra, que pide confirmación. Al confirmar, la fila sale
  // de «Descartadas» enseguida pero el DELETE espera a que el aviso con
  // «Deshacer» se cierre solo (8 s): de ahí el margen de la espera.
  await page.getByRole("button", { name: "Restaurar 1 descartada" }).click();
  const confirmacion = page.getByRole("dialog", { name: "Restaurar la descartada" });
  const [restauracion] = await Promise.all([
    page.waitForResponse(
      (candidata) =>
        candidata.url().includes(`/api/v1/radar/dismissals/${ID}`) && candidata.request().method() === "DELETE",
      { timeout: 20_000 },
    ),
    confirmacion.getByRole("button", { name: "Restaurar", exact: true }).click(),
  ]);
  expect(restauracion.ok(), `DELETE del descarte devolvió ${restauracion.status()}`).toBe(true);
  await expect(bandejas.getByRole("button", { name: /^Descartadas\s*0$/ })).toBeVisible();

  await bandejas.getByRole("button", { name: /^Bandeja\b/ }).click();
  await expect(filaDelRadar(page, TITULO)).toBeVisible();

  await page.reload();
  await expect(filaDelRadar(page, TITULO)).toBeVisible({ timeout: 20_000 });
  expect(await descartadas(page)).not.toContain(ID);
});

test("Intro sobre una señal abre su ficha al lado de la lista y no crea la oportunidad", async ({ page }) => {
  // CU-10
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const altas: string[] = [];
  page.on("request", (peticion) => {
    if (/\/api\/v1\/pursuits(\?|$)/.test(peticion.url()) && peticion.method() === "POST") altas.push(peticion.url());
  });
  await page.goto("/radar");
  const fila = await seleccionarFilaDelRadar(page, TITULO);
  await fila.getByRole("button", { name: `Seleccionar ${TITULO}` }).press("Enter");

  const ficha = page.getByRole("complementary", { name: "Ficha de la licitación" });
  await expect(ficha.getByRole("heading", { name: TITULO })).toBeVisible({ timeout: 20_000 });
  await expect(ficha.getByRole("button", { name: "Abrir oportunidad" })).toBeVisible();
  // Sigue en el Radar, con su fila marcada, y el Tab entra en la ficha.
  await expect(page).toHaveURL(/\/radar\?.*ver=/);
  await expect(fila).toHaveAttribute("data-active", "true");
  await page.keyboard.press("Tab");
  await expect(ficha.locator(":focus")).toHaveCount(1);
  // J pasa a la siguiente y su ficha; al cerrar, el foco vuelve a esa fila.
  await page.keyboard.press("j");
  await expect(fila).toHaveAttribute("data-active", "false");
  const activa = page.locator('[data-active="true"]');
  // La URL se escribe después de marcar la fila: se espera a que cambie.
  const enLaUrl = () => new URL(page.url()).searchParams.get("ver");
  await expect.poll(enLaUrl).not.toBe(ID);
  const id = enLaUrl();
  await expect(activa).toContainText(id!);
  await page.keyboard.press("Escape");
  await expect(ficha).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Detalle de la señal" })).toBeVisible();
  await expect(activa).toContainText(id!);
  await expect(activa.locator(":focus")).toHaveCount(1);
  expect(altas).toEqual([]);
});

test("al volver de la ficha completa siguen la bandeja, el orden y la fila", async ({ page }) => {
  // CU-10
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  await page.goto("/radar");
  await seleccionarFilaDelRadar(page, TITULO);
  const todas = page.getByRole("group", { name: "Bandejas" }).getByRole("button", { name: /^Todas\b/ });
  const orden = page.getByRole("combobox", { name: "Orden" });
  await todas.click();
  await orden.selectOption({ label: "Importe" });

  // Una que no sea la primera: esa es la de por defecto y no probaría nada.
  const segunda = page.locator("[data-active]").nth(1);
  await segunda.getByRole("button", { name: /^Seleccionar / }).click();
  const activa = page.locator('[data-active="true"]');
  const elegida = await segunda.getByRole("button", { name: /^Seleccionar / }).getAttribute("aria-label");
  await page.keyboard.press("Enter");
  const ficha = page.getByRole("complementary", { name: "Ficha de la licitación" });
  await ficha.getByRole("button", { name: "Abrir la ficha completa" }).click();
  await expect(page).toHaveURL(/\/detalle\?.*ficha=completa/, { timeout: 20_000 });

  // Lo mismo por «Volver al Radar», que es una navegación nueva, que por «atrás».
  await page.getByRole("button", { name: "Volver al Radar" }).click();
  await expect(page).toHaveURL(/\/radar\?/);
  await expect(todas).toHaveAttribute("aria-pressed", "true");
  await expect(orden.locator("option:checked")).toHaveText("Importe");
  await expect(activa.getByRole("button", { name: elegida!, exact: true })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/detalle\?.*ficha=completa/);

  await page.goBack();
  await expect(page).toHaveURL(/\/radar\?/);
  await expect(todas).toHaveAttribute("aria-pressed", "true");
  await expect(orden.locator("option:checked")).toHaveText("Importe");
  await expect(activa.getByRole("button", { name: elegida!, exact: true })).toBeVisible();

  // Lo que se cambia con la ficha abierta sigue al cerrarla con «atrás»: esa
  // entrada del historial guarda la lista de antes de abrirla.
  await orden.selectOption({ label: "Plazo" });
  await expect(activa.getByRole("button", { name: elegida!, exact: true })).toBeVisible();
  await page.keyboard.press("j");
  await expect(activa.getByRole("button", { name: elegida!, exact: true })).toHaveCount(0);
  await expect(activa).toHaveCount(1);
  const otra = await activa.getByRole("button", { name: /^Seleccionar / }).getAttribute("aria-label");
  await page.goBack();
  await expect(ficha).toHaveCount(0);
  await expect(page).toHaveURL(/\/radar\?.*orden=plazo/);
  await expect(orden.locator("option:checked")).toHaveText("Plazo");
  await expect(todas).toHaveAttribute("aria-pressed", "true");
  await expect(activa.getByRole("button", { name: otra!, exact: true })).toBeVisible();
});

/** Lo que el servidor tiene descartado para esta cuenta. */
async function descartadas(page: Page): Promise<string[]> {
  const respuesta = await page.request.get("/api/v1/radar/dismissals");
  expect(respuesta.ok(), `GET /radar/dismissals devolvió ${respuesta.status()}`).toBe(true);
  return ((await respuesta.json()) as { ids: string[] }).ids;
}
