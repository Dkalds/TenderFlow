import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * De una cuenta recién creada a las licitaciones que le encajan, empezando por su NIF.
 *
 * El seed no tiene maestro de empresas: es el camino de quien no está en los
 * contratos públicos y dice él qué vende. El de quien sí, con sus tecnologías y
 * sus referencias, lo cubre `primer-dia.test.tsx`.
 */

const NIF = "B12345674"; // pragma: allowlist secret
/** El alta se llama como su titular, que cambia en cada paso y otra vez al saberse cuántos concursos encajan. */
const TITULARES = /empresa\?|¿Con quién trabajas\?|Tu equipo/;

test("del NIF en el Resumen a la empresa creada y a las licitaciones que encajan", async ({ page }) => {
  // CU-53
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const visitadas: string[] = [];
  page.on("framenavigated", (marco) => visitadas.push(marco.url()));
  const alta = page.getByRole("group", { name: TITULARES });

  // ── El Resumen lo pregunta, y Equipo llega con la búsqueda hecha ─────────
  await page.goto("/resumen");
  await page.getByLabel("NIF").fill("b-12.345.674");
  await page.getByLabel("NIF").press("Enter");
  await page.waitForURL(/\/equipo\?tab=organizacion/);

  // ── Sin contratos ganados, pone el nombre y elige qué vende ──────────────
  await expect(alta.getByRole("heading", { name: /Con ese NIF no vemos contratos ganados/ })).toBeVisible();
  await alta.getByLabel("Nombre de tu empresa").fill("Empresa del Primer Día");
  await alta.getByRole("checkbox", { name: "SAP", exact: true }).check();
  await alta.getByRole("button", { name: "Crear mi equipo" }).click();

  // ── Crearla la hace activa, y el alta sigue ──────────────────────────────
  await expect(alta.getByRole("heading", { name: /¿Con quién trabajas\?/ })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Organización activa" })).toContainText("Empresa del Primer Día");

  // ── Quedó guardada: también al recargar ──────────────────────────────────
  await page.reload();
  // Exacto: el aviso de que ya está creada también lo nombra.
  await expect(page.getByText(NIF, { exact: true })).toBeVisible();
  await expect(alta).toHaveCount(0);
  expect(visitadas.filter((url) => url.toUpperCase().includes(NIF))).toEqual([]);
});

test("al acabar, lo primero es ver lo que encaja, y lo suyo ya no se le vuelve a preguntar", async ({ page }) => {
  // CU-53
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const alta = page.getByRole("group", { name: TITULARES });

  await page.goto("/equipo?tab=organizacion");
  await alta.getByRole("button", { name: "Seguir solo con el nombre" }).click();
  await alta.getByLabel("Nombre de tu empresa").fill("Empresa Que Empieza");
  await alta.getByRole("checkbox", { name: /^ERP/ }).check();
  await alta.getByRole("button", { name: "Crear mi equipo" }).click();
  await alta.getByRole("button", { name: "Ahora no" }).click();
  await alta.getByRole("link", { name: /Mira las licitaciones que encajan/ }).click();

  await page.waitForURL((url) => url.pathname === "/radar");
  await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible({ timeout: 20_000 });

  await page.goto("/resumen");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: "Primeros pasos" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByLabel("NIF")).toHaveCount(0);
});

test("quien deja para luego qué vende lo contesta en el Radar, que se queda con eso sin recargar", async ({ page }) => {
  // CU-10
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);
  const alta = page.getByRole("group", { name: TITULARES });
  await page.goto("/equipo?tab=organizacion");
  await alta.getByRole("button", { name: "Seguir solo con el nombre" }).click();
  await alta.getByLabel("Nombre de tu empresa").fill("Empresa Que Lo Deja");
  await expect(alta.getByRole("checkbox", { name: "SAP", exact: true })).toBeVisible();
  await expect(alta.getByRole("button", { name: "Crear mi equipo" })).toBeDisabled();
  await alta.getByRole("button", { name: "Lo elijo luego" }).click();
  await expect(alta.getByRole("heading", { name: /¿Con quién trabajas\?/ })).toBeVisible();

  await page.goto("/radar");
  const nota = page.getByRole("note").filter({ hasText: "No nos consta a qué se dedica tu empresa" });
  await expect(nota).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(SEED_LICITACION.titulo).first()).toBeVisible();
  await nota.getByRole("button", { name: "Elegir qué vendes" }).click();
  await page.getByRole("checkbox", { name: /^ERP/ }).check();
  await page.getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(nota).toHaveCount(0);
  await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible();
  await expect(page.getByText(SEED_LICITACION.titulo)).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Radar" })).toBeFocused();
});
