import { enElBackend } from "./backend";
import { PRESUPUESTO_RECORRIDO_MS, escribirPorApi, expect, test } from "./cuenta-desechable";

/**
 * Invitar a quien no tiene cuenta, que entre con el rol elegido y ascenderla.
 *
 * Si el canje de la invitación falla, la pantalla de acceso se lo calla a
 * propósito (`canjearInvitacion`) y la persona entra sin equipo: solo se ve
 * recorriéndolo. El relevo al quitar a alguien y lo que puede cada rol los
 * cubre la API (`tests/test_escenario_equipo_y_cuentas.py`).
 */

/**
 * Hace de buzón. El enlace solo viaja en el correo, así que se reenvía la
 * invitación, como con «Reenviar», y se devuelve el token en vez de mandarlo.
 */
const ENLACE_DE_LA_INVITACION = `
import sys
from unittest.mock import patch
from services.organizations import list_invitations, resend_invitation

duena, equipo = int(sys.argv[1]), int(sys.argv[2])
[invitacion] = list_invitations(duena, equipo)
with patch("services.organizations._send_invitation_email", return_value=True) as enviar:
    resend_invitation(duena, equipo, invitacion.id)
print(enviar.call_args.args[2])
`;

test("quien recibe una invitación crea su cuenta, entra al equipo solo a leer y puede más cuando la ascienden", async ({
  page,
  cuenta,
  browser,
}) => {
  // CU-12
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS * 2);
  const sello = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  const email = `e2e-invitada-${sello}@example.com`;
  const password = `E2E-${sello}-Ok`; // pragma: allowlist secret -- generada en ejecución
  const { id: equipo } = await escribirPorApi<{ id: number }>(page.request, "POST", "/organizations", {
    name: "Equipo CU-12",
  });

  // ── La dueña invita, solo a leer ─────────────────────────────────────────
  await page.goto("/equipo");
  await page.getByRole("button", { name: "Invitar", exact: true }).click();
  const ficha = page.getByRole("region", { name: "Invitar" });
  await ficha.getByLabel("Correos").fill(email);
  await ficha.getByRole("button", { name: /^Solo lectura/ }).click();
  await ficha.getByRole("button", { name: "Enviar invitación" }).click();
  await page.getByRole("button", { name: "Lista", exact: true }).click();
  const personas = page.getByRole("list", { name: "Personas del equipo" });
  await expect(personas.getByRole("button", { name: new RegExp(email) })).toContainText("Solo lectura");

  // ── La invitada abre el enlace y crea su cuenta ──────────────────────────
  const token = enElBackend(ENLACE_DE_LA_INVITACION, String(cuenta.userId), String(equipo));
  const suNavegador = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  try {
    const suya = await suNavegador.newPage();
    await suya.goto(`/login?invitacion=${encodeURIComponent(token)}`);
    await suya.waitForLoadState("networkidle");
    await expect(suya.getByText("Tienes una invitación a un equipo")).toBeVisible();
    await suya.getByRole("tab", { name: "Crear cuenta" }).click();
    await suya.getByLabel("Nombre").fill("Irene Invitada");
    await suya.locator("#email").fill(email);
    await suya.locator("#password").fill(password);
    await suya.locator("#confirm-password").fill(password);
    await suya.getByRole("button", { name: "Crear cuenta" }).click();
    await suya.waitForURL(/\/resumen/);

    // ── Está en el equipo, y no puede invitar ──────────────────────────────
    await suya.goto("/equipo");
    await expect(suya.getByRole("combobox", { name: "Organización activa" })).toContainText("Equipo CU-12");
    await expect(suya.getByText("Tu equipo: 2 personas.")).toBeVisible();
    await expect(suya.getByRole("button", { name: "Invitar", exact: true })).toHaveCount(0);

    // ── La dueña la asciende ───────────────────────────────────────────────
    await page.reload();
    await page.getByRole("button", { name: "Lista", exact: true }).click();
    const irene = personas.getByRole("button", { name: /Irene Invitada/ });
    await expect(irene).toContainText("Solo lectura");
    await irene.click();
    await page
      .getByRole("region", { name: "Persona elegida" })
      .getByRole("button", { name: /^Administrador/ })
      .click();
    await expect(irene).toContainText("Administrador");

    // ── Y entonces sí ──────────────────────────────────────────────────────
    await suya.reload();
    await expect(suya.getByRole("button", { name: "Invitar", exact: true })).toBeVisible();
  } finally {
    await suNavegador.close();
  }
});
