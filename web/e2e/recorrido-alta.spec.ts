import { test } from "@playwright/test";
import { enElBackend } from "./backend";
import { PRESUPUESTO_RECORRIDO_MS, expect } from "./cuenta-desechable";

/**
 * El alta de producción, del formulario a entrar con la contraseña elegida.
 *
 * La API del E2E corre con el alta abierta (`ALLOW_SELF_REGISTRATION`), que
 * responde 201 con sesión; ese camino lo recorre `recorrido-equipo.spec.ts`. El
 * de producción responde 202 y sigue en el correo, así que aquí esa respuesta la
 * da el test, y el alta la procesa la misma función que llama la ruta. El 403 de
 * quien no tiene acceso lo cubre `tests/test_escenario_acceso_automatico.py`.
 *
 * Activar tiene una cuota de 5 por IP cada 15 minutos: caben los reintentos de
 * CI, pero repetirlo más en local acaba en «Demasiados intentos».
 */

test.use({ storageState: { cookies: [], origins: [] } });

/** Hace de buzón: devuelve el token del enlace en vez de mandarlo. */
const PROCESAR_EL_ALTA = `
import sys
from unittest.mock import patch
from services.email_verification import process_registration
from shared.auth_core import hash_password

email, password, nombre = sys.argv[1:]
with patch("services.email_verification.send_verification_email") as enviar:
    process_registration(email, hash_password(password), nombre)
print(enviar.call_args.args[1])
`;

test("el alta se activa desde el correo, y se entra con la contraseña elegida ahí y no con la del formulario", async ({
  page,
}) => {
  // CU-31
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const sello = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  const email = `e2e-alta-${sello}@example.com`;
  const delFormulario = `Form-${sello}-Ok`;
  const elegida = `Elegida-${sello}-Ok`;

  let token = "";
  await page.route("**/api/v1/auth/register", async (ruta) => {
    const alta = ruta.request().postDataJSON() as { email: string; password: string; display_name: string };
    token = enElBackend(PROCESAR_EL_ALTA, alta.email, alta.password, alta.display_name);
    await ruta.fulfill({ status: 202, json: { detail: "Revisa tu correo." } });
  });

  // ── El formulario ────────────────────────────────────────────────────────
  // Como llega quien abre el correo de «acceso concedido».
  await page.goto(`/login?modo=registro&email=${encodeURIComponent(email)}`);
  await page.waitForLoadState("networkidle");
  await expect(page.locator("#email")).toHaveValue(email);
  await page.getByLabel("Nombre").fill("Ana Alta");
  await page.locator("#password").fill(delFormulario);
  await page.locator("#confirm-password").fill(delFormulario);
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await expect(page.getByText("Revisa tu correo")).toBeVisible();
  await expect(page.getByText(email)).toBeVisible();

  // ── El enlace del correo ─────────────────────────────────────────────────
  await page.goto(`/verificar-correo#token=${token}`);
  await page.locator("#new-password").fill(elegida);
  await page.locator("#confirm-new-password").fill(elegida);
  await page.getByRole("button", { name: "Activar mi cuenta" }).click();
  await page.waitForURL(/\/resumen/);

  // ── Sale, y vuelve a entrar ──────────────────────────────────────────────
  await page.goto("/login");
  await expect(page.getByText(email)).toBeVisible();
  await page.getByRole("button", { name: "Entrar con otra cuenta" }).click();
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(delFormulario);
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page.getByText(/credenciales incorrectas/i)).toBeVisible();

  await page.locator("#password").fill(elegida);
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await page.waitForURL(/\/resumen/);
});
