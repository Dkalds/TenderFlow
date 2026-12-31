import type { Page } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * «Qué busco»: decir a qué te dedicas, guardarlo, verlo aplicado en el Radar y borrarlo.
 *
 * Con cuenta desechable: el perfil decide el orden y la puntuación del Radar
 * de quien lo guarda, y varios specs buscan en el Radar del usuario del seed
 * una fila concreta con los pesos por defecto.
 */

/** La lleva el título de la licitación del seed, y no las de relleno. */
const PALABRA = "municipal";
/** El peso de «Importe» sin perfil propio, y lo que suma un clic. */
const IMPORTE_POR_DEFECTO = 20;
const PASO = 5;

test("el perfil guarda una palabra y un peso, los conserva al recargar, filtra el Radar y se puede borrar", async ({
  page,
}) => {
  // CU-17
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  await page.goto("/mi-perfil");
  const guardar = page.getByRole("button", { name: "Guardar", exact: true });
  const importe = page.getByRole("list", { name: "Puntos de cada criterio" }).getByRole("listitem").filter({
    hasText: "Importe",
  });
  const chip = page.getByRole("button", { name: `Quitar ${PALABRA}` });

  // ── La primera vez ───────────────────────────────────────────────────────
  await page.getByRole("button", { name: "Empezar en blanco" }).click();
  await expect(importe).toContainText(String(IMPORTE_POR_DEFECTO));
  // Nada que guardar: el botón no está.
  await expect(guardar).toHaveCount(0);

  // ── Una palabra y un peso ────────────────────────────────────────────────
  const entrada = page.getByRole("textbox", { name: "Añade una palabra o un CPV" });
  await entrada.fill(PALABRA);
  // Con ⏎, que es el gesto del campo: la pantalla tiene varios «Añadir».
  await entrada.press("Enter");
  await expect(chip).toBeVisible();

  await page.getByRole("button", { name: "Subir Importe" }).click();
  const importeNuevo = String(IMPORTE_POR_DEFECTO + PASO);
  await expect(importe).toContainText(importeNuevo);

  // ── Guardar ──────────────────────────────────────────────────────────────
  const [guardado] = await Promise.all([escrituraDelPerfil(page, "PUT"), guardar.click()]);
  expect(guardado.status(), "PUT /me/profile").toBe(200);
  const cuerpo = JSON.parse(guardado.request().postData() ?? "{}") as {
    weights: Record<string, number>;
    afinidad_keywords: string[];
  };
  expect(cuerpo.afinidad_keywords).toEqual([PALABRA]);
  // El reparto se hace solo: lo que sube «Importe» lo ceden los demás, y lo
  // que se guarda sigue sumando 100 (la penalización va aparte).
  const { organo_anula_frecuente: _penalizacion, ...dimensiones } = cuerpo.weights;
  expect(Object.values(dimensiones).reduce((suma, peso) => suma + peso, 0)).toBe(100);
  await expect(guardar).toHaveCount(0);
  // Lo guardado se queda en pantalla, sin recargar.
  await expect(chip).toBeVisible();
  await expect(importe).toContainText(importeNuevo);

  // ── Sigue ahí al recargar ────────────────────────────────────────────────
  await page.reload();
  await expect(chip).toBeVisible();
  await expect(importe).toContainText(importeNuevo);
  await expect(guardar).toHaveCount(0);

  // ── El Radar, solo con lo que es para ti ─────────────────────────────────
  await page.getByRole("link", { name: "Verlas en el Radar" }).click();
  await expect(page).toHaveURL(/\/radar\?.*para_ti=1/);
  await expect(page.getByRole("button", { name: "Para ti" })).toHaveAttribute("aria-pressed", "true");
  const lista = page.locator('[data-slot="radar-lista"]');
  await expect(lista.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible();
  await expect(page.getByText("Todas las que son para ti")).toBeVisible();

  // ── Borrarlo vuelve al principio ─────────────────────────────────────────
  await page.goto("/mi-perfil");
  await page.getByRole("button", { name: "Eliminar mi perfil" }).click();
  const confirmacion = page.getByRole("group", { name: "Confirmar eliminación del perfil" });
  const [borrado] = await Promise.all([
    escrituraDelPerfil(page, "DELETE"),
    confirmacion.getByRole("button", { name: "Sí, eliminar" }).click(),
  ]);
  expect(borrado.ok(), `DELETE /me/profile devolvió ${borrado.status()}`).toBe(true);

  await page.reload();
  await page.getByRole("button", { name: "Empezar en blanco" }).click();
  await expect(importe).toContainText(String(IMPORTE_POR_DEFECTO));
  await expect(chip).toHaveCount(0);
  // Sin perfil propio no hay nada que borrar: el botón no se ofrece.
  await expect(page.getByRole("button", { name: "Eliminar mi perfil" })).toHaveCount(0);
});

function escrituraDelPerfil(page: Page, metodo: "PUT" | "DELETE") {
  return page.waitForResponse(
    (candidata) => /\/api\/v1\/me\/profile(\?|$)/.test(candidata.url()) && candidata.request().method() === metodo,
  );
}
