import { PRESUPUESTO_RECORRIDO_MS, test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";
import { abrirOportunidadDelInspector, seleccionarFilaDelRadar } from "./radar-fila";

/**
 * Los primeros pasos de una cuenta recién creada, del Resumen a donde se hace
 * cada uno (B5 del plan 2026-10).
 *
 * Con cuenta desechable: una cuenta nueva es justo la que ve los pasos, y abrir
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

  // ── A una cuenta nueva se le pregunta el NIF, y nada más ─────────────────
  await page.goto("/resumen");
  const pregunta = page.getByRole("heading", { level: 1, name: /¿Cuál es el NIF de tu empresa\?/ });
  const pasos = page.getByRole("region", { name: "Primeros pasos" });
  const paso = (titulo: string) => pasos.getByRole("listitem").filter({ hasText: titulo });
  await expect(pregunta).toBeVisible({ timeout: 20_000 });
  await expect(pasos).toHaveCount(0);

  // ── Con «Ahora no» ve los pasos y adónde lleva cada uno ──────────────────
  await page.getByRole("button", { name: "Ahora no" }).click();
  await expect(pregunta).toHaveCount(0);
  await expect(pasos.getByRole("heading", { name: "Primeros pasos" })).toBeVisible({ timeout: 20_000 });
  await expect(pasos.getByRole("listitem")).toHaveCount(3);
  for (const [titulo, destino] of [
    [ORGANIZACION, "/equipo?tab=organizacion#nueva-organizacion"],
    [ALERTA, "/mi-watchlist"],
    [OPORTUNIDAD, "/equipo?tab=organizacion#encuentra-licitaciones"],
  ]) {
    await expect(pasos.getByRole("link", { name: new RegExp(titulo) })).toHaveAttribute("href", destino);
  }

  // ── La organización se crea en Equipo › Empresa ──────────────────────────
  await pasos.getByRole("link", { name: new RegExp(ORGANIZACION) }).click();
  await page.waitForURL((url) => url.pathname === "/equipo" && url.searchParams.get("tab") === "organizacion");
  await expect(page.getByRole("tab", { name: "Empresa" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("group", { name: "¿Cuál es el NIF de tu empresa?" })).toBeVisible();

  // ── Sin oportunidades, su paso lleva a buscar licitaciones ───────────────
  // El seed no tiene maestro de empresas. La vía manual permite comprobar
  // una licitación antes de crear la organización, sin dar de alta reglas.
  await page.goto("/resumen");
  await pasos.getByRole("link", { name: new RegExp(OPORTUNIDAD) }).click();
  const busqueda = page.getByRole("group", { name: "Encuentra licitaciones para tu empresa" });
  await expect(busqueda.getByRole("heading")).toBeInViewport();
  await busqueda.getByRole("button", { name: "Elegir criterios a mano" }).click();
  await busqueda.getByLabel("Palabra clave").fill("ERP");
  await busqueda.getByRole("button", { name: "Ver licitaciones" }).click();
  await expect(busqueda.getByRole("button", { name: `Seguir ${SEED_LICITACION.tituloRadar}` })).toBeEnabled();
  await busqueda.getByRole("button", { name: "Ahora no" }).click();
  await expect(busqueda.getByText(/No se ha creado ninguna alerta/)).toBeVisible();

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
  const oportunidad = new URL(page.url()).pathname;

  await page.goto("/resumen");
  // La organización sigue pendiente, así que los pasos siguen; el de la
  // oportunidad ya no es un enlace: está hecho.
  await expect(paso(OPORTUNIDAD)).toContainText("hecho", { timeout: 20_000 });
  await expect(paso(OPORTUNIDAD).getByRole("link")).toHaveCount(0);
  await expect(paso(ORGANIZACION)).toContainText("pendiente");

  // ── CU-51: en el mapa es suya, con un filtro puesto también ──────────────
  // Solo las licitaciones: el rótulo «Hoy, 1 de enero» también es un botón, y sale los días en que cabe.
  const marcas = page.getByRole("group", { name: "Carta de cierres" }).getByRole("button", { name: /\. Cierra / });
  const suya = marcas.and(page.getByRole("button", { name: `Tuya. ${SEED_LICITACION.tituloRadar}` }));
  await expect(suya).toBeVisible();
  await page.goto(`/resumen?${new URLSearchParams({ ccaa: "País Vasco" })}`);
  await expect(marcas).toHaveCount(1);
  await suya.press("Enter");
  const ficha = page.getByRole("region", { name: "Licitación elegida" });
  await expect(ficha.getByRole("heading", { name: SEED_LICITACION.tituloRadar })).toBeVisible();
  await ficha.getByRole("link", { name: "Abrir en Oportunidades" }).click();
  await page.waitForURL((url) => url.pathname === oportunidad);
});
