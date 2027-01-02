import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * Una regla de alerta, de la frase con que se escribe al borrado, en Mi Watchlist.
 *
 * Con cuenta desechable: una regla activa del usuario del seed le llenaría la
 * campana y la Agenda («señales») al resto de la suite.
 */

/** Sale en el título de un único expediente del seed: el que el Radar lista. */
const PALABRA = "ERP";

test("una regla escrita con palabras enseña lo que casa, sobrevive a la recarga y se borra", async ({ page }) => {
  // CU-04
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  await page.goto("/mi-watchlist");
  // Sin reglas, lo primero es decir qué vigilar.
  const primerDia = page.getByRole("heading", { name: /Dinos qué vigilar/ });
  await expect(primerDia).toBeVisible();

  // ── Escribirla y ver qué entraría antes de guardarla ─────────────────────
  const [vistaPrevia] = await Promise.all([
    page.waitForResponse(
      (candidata) =>
        candidata.url().includes("/api/v1/watchlist/rules/preview") && candidata.request().method() === "POST",
    ),
    page.getByRole("textbox", { name: "Escríbelo con tus palabras" }).fill(PALABRA),
  ]);
  expect(vistaPrevia.status(), "POST /watchlist/rules/preview").toBe(200);
  const { total } = (await vistaPrevia.json()) as { total: number };
  expect(total, `ningún expediente del seed contiene «${PALABRA}»`).toBeGreaterThan(0);
  await expect(page.getByRole("heading", { name: `Así entraría hoy: ${total}` })).toBeVisible();

  // ── Encenderla ───────────────────────────────────────────────────────────
  const [alta] = await Promise.all([
    page.waitForResponse(
      (candidata) =>
        /\/api\/v1\/watchlist\/rules(\?|$)/.test(candidata.url()) && candidata.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Encender", exact: true }).click(),
  ]);
  expect(alta.status(), "POST /watchlist/rules").toBe(201);

  // Lo que casa es lo que contó la vista previa: la placa de la regla lleva la
  // misma cifra, y los resultados, el expediente.
  const resultados = page.getByRole("region", { name: "Resultados de tus reglas" });
  await expect(page.getByRole("heading", { name: /Vigilamos por ti/ })).toBeVisible();
  const placa = page.getByRole("button", { name: new RegExp(`^${total} abiertas? de\\s*${PALABRA}`) });
  await expect(placa).toBeVisible();
  const coincidencia = resultados.getByRole("link", { name: SEED_LICITACION.tituloRadar });
  await expect(coincidencia).toBeVisible();
  await expect(coincidencia).toHaveAttribute("href", `/detalle?lic=${SEED_LICITACION.radarId}`);

  // ── Es del servidor, no de la pestaña ────────────────────────────────────
  await page.reload();
  await expect(placa).toBeVisible();
  await expect(coincidencia).toBeVisible();
  // Con una regla puesta, el alta se pide aparte y los resultados van delante.
  await expect(page.getByRole("textbox", { name: "Escríbelo con tus palabras" })).toHaveCount(0);

  // ── Decidir desde la lista: guardar en favoritos y descartar ─────────────
  await resultados.getByRole("button", { name: `Guardar en favoritos: ${SEED_LICITACION.tituloRadar}` }).click();
  await expect(
    resultados.getByRole("button", { name: `Quitar de favoritos: ${SEED_LICITACION.tituloRadar}` }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Favoritos" }).click();
  await expect(page).toHaveURL(/[?&]tab=favoritos/);
  await page.reload();
  const favoritos = page.getByRole("region", { name: "Favoritos" });
  const guardada = favoritos.getByRole("link", { name: SEED_LICITACION.tituloRadar, exact: true });
  await expect(guardada).toBeVisible();

  // CU-03: quitarla y deshacerlo la devuelve con su nota, también tras recargar.
  await favoritos.getByRole("button", { name: "Añadir una nota" }).click();
  await favoritos.getByRole("textbox").fill("Pedir aclaración del lote 2");
  await favoritos.getByRole("button", { name: "Guardar nota" }).click();
  await favoritos.getByRole("button", { name: `Quitar de favoritos: ${SEED_LICITACION.tituloRadar}` }).click();
  await expect(guardada).toHaveCount(0);
  const [nota] = await Promise.all([
    page.waitForResponse((candidata) => /\/watchlist\/items\/.+\/nota$/.test(candidata.url())),
    page.getByRole("button", { name: "Deshacer", exact: true }).click(),
  ]);
  expect(nota.ok(), `PUT de la nota devolvió ${nota.status()}`).toBe(true);
  await page.reload();
  await expect(favoritos.getByText("Pedir aclaración del lote 2")).toBeVisible();
  await page.getByRole("tab", { name: /^Vigilancia/ }).click();

  await resultados.getByRole("button", { name: `Descartar: ${SEED_LICITACION.tituloRadar}` }).click();
  await expect(coincidencia).toHaveCount(0);
  await page.getByRole("button", { name: "Deshacer", exact: true }).click();
  await expect(coincidencia).toBeVisible();

  // ── Borrarla ─────────────────────────────────────────────────────────────
  // En su ficha. Pide confirmación, y como es la única activa avisa de que se va el resumen.
  await placa.click();
  await page.getByRole("button", { name: "Eliminar regla" }).click();
  await expect(page.getByText("Es tu única regla activa")).toBeVisible();
  const [baja] = await Promise.all([
    page.waitForResponse(
      (candidata) =>
        /\/api\/v1\/watchlist\/rules\/\d+/.test(candidata.url()) && candidata.request().method() === "DELETE",
    ),
    page.getByRole("button", { name: "Sí, eliminar" }).click(),
  ]);
  expect(baja.ok(), `DELETE de la regla devolvió ${baja.status()}`).toBe(true);

  await expect(primerDia).toBeVisible();
  // Sin reglas activas no hay nada que combinar: la sección entera se va.
  await expect(resultados).toHaveCount(0);

  await page.reload();
  await expect(primerDia).toBeVisible();
});
