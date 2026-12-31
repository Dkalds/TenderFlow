import type { Page, Response } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * Un órgano, de buscarlo entre todos a dejar de seguirlo.
 *
 * Con cuenta desechable: lo que se sigue es de la organización. Con el usuario
 * del seed, un test que se quedara a medias dejaría «Ministerio de Hacienda»
 * seguido para todos los que vinieran detrás.
 */

const ORGANO = SEED_LICITACION.organo;
const NOTA = "Renueva el parque de equipos cada cuatro años.";

test("se busca un órgano, se sigue, se anota en su ficha y se deja de seguir", async ({ page }) => {
  // CU-11
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  await page.goto("/organos");
  await expect(page.getByText("Todavía no sigues ningún órgano")).toBeVisible();

  // ── Buscarlo: el campo lleva a Todos ─────────────────────────────────────
  await page.getByRole("searchbox", { name: "Buscar un órgano" }).fill(ORGANO);
  await page.waitForURL(/\/organos\?.*vista=todos/);
  const fila = page
    .getByRole("table", { name: "Todos los órganos" })
    .getByRole("row")
    .filter({ has: page.getByRole("link", { name: ORGANO, exact: true }) });
  await expect(fila).toHaveCount(1);

  // ── Seguirlo desde su fila ───────────────────────────────────────────────
  const alta = escritura(page, "POST", /\/api\/v1\/cuentas(\?|$)/);
  await fila.getByRole("button", { name: `Seguir a ${ORGANO}` }).click();
  expect((await alta).status(), "POST /cuentas").toBe(201);
  await expect(fila.getByRole("button", { name: `Siguiendo a ${ORGANO}` })).toBeVisible();

  // ── Su ficha ─────────────────────────────────────────────────────────────
  await fila.getByRole("link", { name: ORGANO, exact: true }).click();
  await page.waitForURL(/\/organos\/ficha\?organo=/);
  await expect(page.getByRole("heading", { level: 1, name: ORGANO })).toBeVisible();
  for (const bloque of ["Próximos 12 meses", "Tu equipo", "Cómo contrata"]) {
    await expect(page.getByRole("heading", { level: 2, name: bloque })).toBeVisible();
  }

  await page.getByRole("button", { name: "Escribir una nota" }).click();
  const dialogo = page.getByRole("dialog", { name: "Editar el nombre y la nota" });
  await dialogo.getByLabel("Nota").fill(NOTA);
  await dialogo.getByRole("button", { name: "Guardar" }).click();
  await expect(dialogo).toBeHidden();

  // La ficha es una URL, no un estado de la lista: aguanta una recarga.
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: ORGANO })).toBeVisible();
  await expect(page.getByText(NOTA)).toBeVisible();

  // ── Está entre los seguidos ──────────────────────────────────────────────
  await page.getByRole("main").getByRole("link", { name: "Órganos", exact: true }).click();
  const seguido = page
    .getByRole("table", { name: "Órganos que sigue tu equipo" })
    .getByRole("link", { name: ORGANO, exact: true });
  await expect(seguido).toBeVisible();
  await seguido.click();
  // La lista tiene el mismo botón: hay que haber llegado a la ficha.
  await expect(page.getByRole("heading", { level: 1, name: ORGANO })).toBeVisible();

  // ── Dejar de seguirlo, arrepentirse y dejarlo del todo ───────────────────
  const boton = page.getByRole("button", { name: `Siguiendo a ${ORGANO}` });
  await dejar(page);
  await page.getByRole("button", { name: "Deshacer" }).click();
  await expect(boton).toBeVisible();
  await expect(page.getByText(NOTA)).toBeVisible();

  await dejar(page);
  await page.goto("/organos");
  await expect(page.getByText("Todavía no sigues ningún órgano")).toBeVisible();
});

const escritura = (page: Page, metodo: string, ruta: RegExp): Promise<Response> =>
  page.waitForResponse((respuesta) => ruta.test(respuesta.url()) && respuesta.request().method() === metodo);

async function dejar(page: Page) {
  const baja = escritura(page, "DELETE", /\/api\/v1\/cuentas\/\d+/);
  await page.getByRole("button", { name: `Siguiendo a ${ORGANO}` }).click();
  expect((await baja).ok(), "DELETE /cuentas/{id}").toBe(true);
  await expect(page.getByRole("button", { name: `Seguir a ${ORGANO}` })).toBeVisible();
}
