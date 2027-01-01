import { readFile } from "node:fs/promises";
import { PRESUPUESTO_RECORRIDO_MS, escribirPorApi, expect, test } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * Subir la propuesta a la oportunidad, descargarla igual y retirarla.
 *
 * La subida va en cuerpo crudo y la descarga por un enlace firmado, las dos a
 * través del proxy de Next: es lo que aquí se prueba. Los permisos los
 * cubre `tests/test_escenario_adjuntos.py`, y los topes,
 * `tests/test_unit_rutas_adjuntos_contrato.py`. La API necesita
 * `DOCUMENT_BLOB_DIR`: sin almacén la pantalla no ofrece subir nada.
 */

// Con tilde: el nombre viaja codificado en una cabecera. En un contenedor sin
// configuración regional UTF-8, Chromium lo guarda como «download»: LC_ALL=C.UTF-8.
const NOMBRE = "Propuesta técnica.pdf";
// Bytes que no son UTF-8: si algo los tratase como texto, volverían cambiados.
const CONTENIDO = Buffer.concat([
  Buffer.from("%PDF-1.4\n"),
  Buffer.from([0xff, 0xfe, 0x00, 0x80]),
  Buffer.from("\n%%EOF\n"),
]);

test("un adjunto se sube, se descarga idéntico, no se duplica y se retira", async ({ page }) => {
  // CU-27
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const { id } = await escribirPorApi<{ id: number }>(page.request, "POST", "/pursuits", {
    licitacion_id: SEED_LICITACION.id,
  });
  const fichero = { name: NOMBRE, mimeType: "application/pdf", buffer: CONTENIDO };
  const selector = page.getByLabel("Elegir el fichero que se adjunta");
  const adjuntos = page.getByRole("list", { name: "Adjuntos de la oportunidad" }).getByRole("listitem");

  // ── Subir ────────────────────────────────────────────────────────────────
  await page.goto(`/oportunidades/${id}?tab=oferta`);
  await expect(page.getByText("Sin adjuntos todavía")).toBeVisible();
  await selector.setInputFiles(fichero);
  await expect(adjuntos).toHaveCount(1);
  await expect(adjuntos).toContainText(NOMBRE);
  await expect(adjuntos).toContainText("subido por Recorrido E2E");

  // ── El mismo otra vez, no ────────────────────────────────────────────────
  await selector.setInputFiles({ ...fichero, name: "copia.pdf" });
  await expect(page.getByText("Ese mismo fichero ya está adjunto a esta oportunidad.")).toBeVisible();

  // ── Sigue ahí al volver, y baja idéntico ─────────────────────────────────
  await page.reload();
  await expect(adjuntos).toHaveCount(1);
  const [descarga] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: `Descargar ${NOMBRE}` }).click(),
  ]);
  expect(descarga.suggestedFilename()).toBe(NOMBRE);
  expect((await readFile(await descarga.path())).equals(CONTENIDO), "el fichero descargado no es el subido").toBe(true);

  // ── Retirar ──────────────────────────────────────────────────────────────
  await page.getByRole("button", { name: `Retirar ${NOMBRE}` }).click();
  await page.getByRole("group", { name: "Confirmar retirada" }).getByRole("button", { name: "Retirar" }).click();
  await expect(page.getByText("Sin adjuntos todavía")).toBeVisible();
});
