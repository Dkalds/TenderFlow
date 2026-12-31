import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";
import { abrirOportunidadDelInspector, seleccionarFilaDelRadar } from "./radar-fila";

/**
 * Los primeros pasos de una cuenta recién creada, del Resumen a donde se hace
 * cada uno (B5 del plan 2026-10).
 *
 * Con cuenta desechable: una cuenta nueva es justo la que ve la banda, y abrir
 * una oportunidad le cambia el tablero y la Agenda a quien la abre.
 *
 * Solo tiene la organización personal, que no declara NIF ni capacidad: su paso
 * es crear una de equipo.
 */

const ORGANIZACION = "Crea tu organización";
const ALERTA = "Crea tu primera alerta";
const OPORTUNIDAD = "Abre tu primera oportunidad";

test("los primeros pasos llevan a crear la organización, la alerta y la primera oportunidad, y se marcan solos", async ({
  page,
}) => {
  // CU-34
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS);

  // ── Una cuenta nueva ve los pasos y adónde lleva cada uno ────────────────
  await page.goto("/resumen");
  await expect(page.getByRole("heading", { name: "Primeros pasos" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("link", { name: new RegExp(ORGANIZACION) })).toHaveAttribute(
    "href",
    "/equipo?tab=organizacion#nueva-organizacion",
  );
  await expect(page.getByRole("link", { name: new RegExp(OPORTUNIDAD) })).toHaveAttribute("href", "/radar");
  await expect(page.locator("li").filter({ hasText: ALERTA })).toBeVisible();

  // El seed no tiene maestro de empresas. La vía manual permite comprobar
  // una licitación antes de completar la organización, sin dar de alta reglas.
  const pasos = page.getByRole("region", { name: "Primeros pasos" });
  await pasos.getByRole("button", { name: "Elegir criterios a mano" }).click();
  await pasos.getByLabel("Palabra clave").fill("ERP");
  await pasos.getByRole("button", { name: "Ver licitaciones" }).click();
  await expect(pasos.getByRole("button", { name: `Seguir ${SEED_LICITACION.tituloRadar}` })).toBeEnabled();
  await pasos.getByRole("button", { name: "Ahora no" }).click();
  await expect(pasos.getByText(/No se ha creado ninguna alerta/)).toBeVisible();

  // ── La organización se crea en Equipo › Organización ─────────────────────
  await page.getByRole("link", { name: new RegExp(ORGANIZACION) }).click();
  await page.waitForURL((url) => url.pathname === "/equipo" && url.searchParams.get("tab") === "organizacion");
  await expect(page.getByRole("tab", { name: "Organización" })).toHaveAttribute("aria-selected", "true");

  // ── Abrir una oportunidad marca su paso ──────────────────────────────────
  await page.goto("/radar");
  await seleccionarFilaDelRadar(page, SEED_LICITACION.tituloRadar);
  const [alta] = await Promise.all([
    page.waitForResponse(
      (candidata) => /\/api\/v1\/pursuits(\?|$)/.test(candidata.url()) && candidata.request().method() === "POST",
    ),
    abrirOportunidadDelInspector(page).click(),
  ]);
  expect(alta.status(), "POST /pursuits").toBe(201);
  await page.waitForURL(/\/oportunidades\/\d+$/);

  await page.goto("/resumen");
  // La organización sigue pendiente, así que la banda sigue; el paso de la
  // oportunidad ya no es un enlace: está hecho.
  const pasoOportunidad = page.locator("li").filter({ hasText: OPORTUNIDAD });
  await expect(pasoOportunidad).toContainText("hecho", { timeout: 20_000 });
  await expect(pasoOportunidad.getByRole("link")).toHaveCount(0);
  await expect(page.locator("li").filter({ hasText: ORGANIZACION })).toContainText("pendiente");
});
