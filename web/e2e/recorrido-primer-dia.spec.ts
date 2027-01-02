import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";

/**
 * De una cuenta recién creada a una empresa con su NIF, sin salir de Equipo › Empresa.
 *
 * El seed no tiene maestro de empresas: es el camino de quien aún no ha ganado
 * ningún contrato. El de quien sí, con sus tecnologías y sus referencias, lo
 * cubre `primer-dia.test.tsx`.
 */

const NIF = "B12345674"; // pragma: allowlist secret

test("con el NIF y el nombre queda creada la empresa, y sigue activa al recargar", async ({ page }) => {
  // CU-53
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const alta = page.getByRole("group", { name: /empresa\?|Tu equipo/ });

  await page.goto("/equipo?tab=organizacion");
  await alta.getByLabel("NIF").fill("b-12.345.674");
  await alta.getByRole("button", { name: "Buscar", exact: true }).click();

  // ── Sin contratos ganados, basta el nombre ───────────────────────────────
  await expect(alta.getByRole("heading", { name: /Con ese NIF no vemos contratos ganados/ })).toBeVisible();
  await alta.getByLabel("Nombre de tu empresa").fill("Empresa del Primer Día");
  await alta.getByRole("button", { name: "Crear mi equipo" }).click();

  // ── Crearla la hace activa, y el alta sigue ──────────────────────────────
  await expect(alta.getByRole("heading", { name: /¿Con quién trabajas\?/ })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Organización activa" })).toContainText("Empresa del Primer Día");
  await alta.getByRole("button", { name: "Ahora no" }).click();
  await alta.getByRole("button", { name: /Completa lo que falta/ }).click();

  // ── Ya en Empresa, y también al volver ───────────────────────────────────
  // Exacto: el aviso de que ya está creada también lo nombra.
  await expect(page.getByText(NIF, { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText(NIF, { exact: true })).toBeVisible();
  await expect(alta).toHaveCount(0);
});
