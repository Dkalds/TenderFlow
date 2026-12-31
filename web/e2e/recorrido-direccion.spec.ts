import type { Page, Response } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";

/**
 * Dirección: el resultado, el detalle y la carga por persona. La actividad del
 * equipo vive en Equipo y su enlace de siempre sigue llegando.
 *
 * Con cuenta desechable: quien se da de alta es la propietaria de su
 * organización personal, que es justo el rol que ve Dirección. Con el usuario
 * del seed el recorrido dependería de qué oportunidades le dejaron otros specs.
 *
 * No se afirma ninguna cifra: con una organización recién creada no hay
 * cierres, y la pantalla no publica tasas por debajo del mínimo. Lo que se
 * comprueba es que cada vista pide su endpoint, la API contesta 200 y la vista
 * pinta su contenido y no un fallo.
 */

/** La respuesta GET de `ruta` (sin query), contestada mientras se ejecuta `accion`. */
async function conRespuesta(page: Page, ruta: string, accion: () => Promise<unknown>): Promise<Response> {
  const patron = new RegExp(`${ruta.replaceAll("/", "\\/")}(\\?|$)`);
  const [respuesta] = await Promise.all([
    page.waitForResponse((candidata) => patron.test(candidata.url()) && candidata.request().method() === "GET"),
    accion(),
  ]);
  return respuesta;
}

test("la propietaria ve el resultado, la carga por persona y la actividad del equipo", async ({ page, cuenta }) => {
  // CU-24
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);

  // ── Resultado ────────────────────────────────────────────────────────────
  const cuadro = await conRespuesta(page, "/api/v1/pursuits/direccion", () => page.goto("/direccion"));
  expect(cuadro.status(), "GET /pursuits/direccion").toBe(200);
  // La cuenta acaba de nacer: empieza por el objetivo, no por cifras sin base.
  await expect(page.getByRole("heading", { name: "¿Hasta dónde quieres llegar?" })).toBeVisible();
  await expect(page.getByText("No se ha podido cargar Dirección")).toHaveCount(0);
  await expect(page.getByText("Dirección es solo para propietarios y administradores")).toHaveCount(0);

  await page.getByRole("button", { name: "Fijar el objetivo del año" }).click();
  await page.getByLabel("Importe adjudicado que quieres ganar al año (€)").fill("1.500.000");
  await page.getByRole("button", { name: "Guardar objetivo" }).click();
  await expect(page.getByText(/^Tu objetivo de \d{4} son 1,5\sM\s?€\./)).toBeVisible();

  // ── Detalle: sin cierres no abre seis capas vacías ───────────────────────
  await page.goto("/direccion?vista=detalle");
  await expect(page.getByText("Todavía no hay resultados que mirar")).toBeVisible();

  // ── Equipo: sin horas que repartir lo dice, y cada persona tiene su fila ──
  const carga = await conRespuesta(page, "/api/v1/pursuits/direccion/carga", () => page.goto("/direccion?vista=carga"));
  expect(carga.status(), "GET /pursuits/direccion/carga").toBe(200);
  await expect(page.getByText("Aún no hay horas que repartir.")).toBeVisible();
  await page.getByText(/abiertas hoy, persona a persona$/).click();
  const avisos = page.getByRole("table", { name: "Avisos por persona" });
  await expect(avisos.getByRole("row").filter({ hasText: cuenta.nombre })).toBeVisible();

  // ── Actividad del equipo ─────────────────────────────────────────────────
  const pulso = await conRespuesta(page, "/api/v1/pursuits/pulso", () => page.goto("/direccion?vista=actividad"));
  expect(pulso.status(), "GET /pursuits/pulso").toBe(200);
  await expect(page).toHaveURL(/\/equipo\?.*tab=actividad/);
  // Sin oportunidades todavía, la vista lo dice en vez de quedarse en blanco.
  await expect(page.getByText("Cada oferta que abras saldrá aquí.")).toBeVisible();

  // El listado de cada movimiento se pide al abrirlo.
  const actividad = await conRespuesta(page, "/api/v1/pursuits/actividad", () =>
    page.getByRole("button", { name: "Ver todos" }).click(),
  );
  expect(actividad.status(), "GET /pursuits/actividad").toBe(200);
  await expect(page.getByText("No se ha podido cargar la actividad")).toHaveCount(0);
  await expect(page.getByText("Sin actividad", { exact: true })).toBeVisible();
});
