import { createHmac } from "node:crypto";
import type { Page } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, test, expect, type CuentaDesechable } from "./cuenta-desechable";

/**
 * Activar el segundo paso y volver a entrar con él.
 *
 * Un fallo aquí deja a la persona fuera de su cuenta. Los códigos salen de la
 * clave que enseña la pantalla, como en la app del móvil. Quitarlo y los
 * rechazos los cubre la API (`tests/test_escenario_cuenta_y_acceso.py`), y
 * regenerar los de recuperación, `tests/test_auth_totp_alta_y_baja.py`.
 */

/** El código de la app (RFC 6238: SHA-1, 30 s, seis cifras), *periodos* más allá de ahora. */
function codigoDeLaApp(clave: string, periodos = 0): string {
  const base32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"; // pragma: allowlist secret -- el alfabeto, no una clave
  const bits = [...clave].map((c) => base32.indexOf(c).toString(2).padStart(5, "0")).join("");
  const bytes = Buffer.from((bits.match(/.{8}/g) ?? []).map((octeto) => parseInt(octeto, 2)));
  const contador = Buffer.alloc(8);
  contador.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + periodos));
  const huella = createHmac("sha1", bytes).update(contador).digest();
  const valor = huella.readUInt32BE(huella[19] & 0xf) & 0x7fffffff;
  return String(valor % 1_000_000).padStart(6, "0");
}

/** Cierra la sesión del navegador y entra con correo y contraseña, hasta el segundo paso. */
async function entrarHastaElSegundoPaso(page: Page, { email, password }: CuentaDesechable) {
  await page.context().clearCookies();
  await page.goto("/login");
  await page.waitForLoadState("networkidle");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page.getByLabel("Código de verificación")).toBeVisible();
}

test("con el segundo paso activado, entrar pide el código de la app o uno de recuperación", async ({
  page,
  cuenta,
}) => {
  // CU-25
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);

  // ── Activarlo ────────────────────────────────────────────────────────────
  await page.goto("/mi-perfil?vista=cuenta");
  const fila = page.locator("#segundo-paso");
  await expect(fila).toContainText("Sin activar");
  await fila.getByRole("button", { name: "Activar", exact: true }).click();
  const clave = (await fila.locator("code").innerText()).replace(/\s/g, "");
  await fila.getByLabel("Código de seis cifras").fill(codigoDeLaApp(clave));
  await fila.getByRole("button", { name: "Confirmar" }).click();

  const recuperacion = fila.getByRole("list", { name: "Códigos de recuperación" }).getByRole("listitem");
  await expect(recuperacion).toHaveCount(10);
  const deRecuperacion = await recuperacion.first().innerText();
  await fila.getByRole("button", { name: "Ya los he guardado" }).click();
  await expect(fila).toContainText("Activado, con tu app de códigos");

  // ── La contraseña sola ya no basta ───────────────────────────────────────
  // A la API y no a la pantalla: la sesión a medias ya existe, y es la API quien la frena.
  const misDatos = async () => (await page.request.get("/api/v1/me/account")).status();
  await entrarHastaElSegundoPaso(page, cuenta);
  expect(await misDatos(), "la sesión sin el segundo paso lee los datos de la cuenta").toBe(403);

  // ── Con el código de la app ──────────────────────────────────────────────
  // El siguiente y no el de ahora: cada uno vale una vez, y el servidor admite
  // un periodo de adelanto. Así no hay que esperar 30 s.
  await page.getByLabel("Código de verificación").fill(codigoDeLaApp(clave, 1));
  await page.getByRole("button", { name: "Verificar" }).click();
  await page.waitForURL(/\/resumen/);
  expect(await misDatos()).toBe(200);

  // ── Y sin el móvil, con uno de recuperación ──────────────────────────────
  await entrarHastaElSegundoPaso(page, cuenta);
  await page.getByLabel("Código de verificación").fill(deRecuperacion);
  await page.getByRole("button", { name: "Verificar" }).click();
  await page.waitForURL(/\/resumen/);
});
