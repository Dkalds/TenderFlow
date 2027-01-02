import type { Page } from "@playwright/test";
import { enElBackend } from "./backend";
import { PRESUPUESTO_RECORRIDO_MS, escribirPorApi, expect, formarEquipo, test } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * Enterarse desde la campana de lo que le concierne a uno (CU-29).
 *
 * Dos avisos de clases distintas, como en `tests/test_escenario_campana.py`:
 * la alerta de una regla propia y la mención de una compañera en el hilo de
 * una oportunidad del equipo. Ninguno lo escribe una persona: los escriben el
 * job de reglas y el despachador de eventos, que el E2E no tiene en marcha y
 * por eso se lanzan a mano (`backend.ts`), en el orden del cierre.
 *
 * Lo que el recorrido comprueba es lo que la persona quiere: que mirar la
 * campana no le marca nada, que cada aviso se marca al abrirlo, que «Ver
 * todas» separa leídos de sin leer, que la regla se pausa sin salir de ahí y
 * que «Marcar todo como leído» la deja a cero.
 *
 * La regla se crea en Mi Watchlist y no por la API: es donde la crea quien
 * pertenece a un equipo, y es el camino que tiene que llegar a su campana.
 */

const FRASE = "ERP"; // casa con un único expediente del seed: el del Radar
const REGLA = "ERP (genérico)"; // el nombre que le pone lo entendido: la tecnología
const TITULO_ALERTA = `1 licitación nueva para «${REGLA}»`;
const MENCION = `Te han mencionado en un comentario: ${SEED_LICITACION.radarId}`;

test("la campana enseña solo lo tuyo, lo marca al abrirlo y pausa la regla sin salir de ella", async ({
  page,
  cuenta,
  companera,
}) => {
  // CU-29
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS * 2);

  // ── Su regla, creada donde la crea una persona: en Mi Watchlist ──────────
  // Con el equipo ya formado, que la consola elige como organización activa.
  const oid = await formarEquipo(page.request, companera, "Equipo CU-29");
  await page.goto("/mi-watchlist");
  await page.getByRole("textbox", { name: "Escríbelo con tus palabras" }).fill(FRASE);
  const [alta] = await Promise.all([
    page.waitForResponse(
      (respuesta) =>
        /\/api\/v1\/watchlist\/rules(\?|$)/.test(respuesta.url()) && respuesta.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Encender", exact: true }).click(),
  ]);
  expect(alta.status(), "POST /watchlist/rules").toBe(201);
  await expect(page.getByRole("heading", { name: /Vigilamos por ti/ })).toBeVisible();

  // ── Y una mención de la compañera en una oportunidad del equipo ──────────
  const { id: pid } = await escribirPorApi<{ id: number }>(page.request, "POST", "/pursuits", {
    licitacion_id: SEED_LICITACION.radarId,
    organization_id: oid,
  });
  await escribirPorApi(companera.api, "POST", `/pursuits/${pid}/comments?organization_id=${oid}`, {
    body: `@{${cuenta.nombre}} ¿miras la solvencia técnica?`,
  });
  enElBackend(
    "from scheduler.watchlist_rules_alerts import check_rules_and_notify\n" +
      "from scheduler.jobs.event_dispatch import dispatch_pending\n" +
      "check_rules_and_notify()\n" +
      "dispatch_pending()",
  );

  // ── Mirar la campana no marca nada ───────────────────────────────────────
  await page.goto("/resumen");
  await expect(campana(page, 2)).toBeVisible({ timeout: 20_000 });
  await campana(page, 2).click();
  const ventana = page.getByRole("dialog", { name: "Notificaciones" });
  // El nombre sigue con el detalle del aviso: qué licitación, qué comentario.
  const alerta = ventana.getByRole("link", { name: `${TITULO_ALERTA} (sin leer)` });
  const mencion = ventana.getByRole("link", { name: `${MENCION} (sin leer)` });
  await expect(alerta).toBeVisible();
  await expect(mencion).toBeVisible();
  // Las dos llevan a la oportunidad (el expediente de la regla ya es una del equipo); la mención, a su hilo.
  await expect(mencion).toHaveAttribute("href", `/oportunidades/${pid}?tab=conversacion`);
  await expect(alerta).toHaveAttribute("href", `/oportunidades/${pid}`);
  // Solo lo suyo: los expedientes publicados estos días son de Licitaciones, no de aquí.
  await expect(ventana.getByRole("link", { name: /\(sin leer\)/ })).toHaveCount(2);
  await page.keyboard.press("Escape");
  await page.reload();
  await expect(campana(page, 2)).toBeVisible({ timeout: 20_000 });

  // ── Abrir la mención la marca a ella sola ────────────────────────────────
  await campana(page, 2).click();
  await mencion.click();
  await page.waitForURL((url) => url.pathname === `/oportunidades/${pid}`);
  // Se abre el hilo donde le escriben, encima de la ficha.
  const hilo = page.getByRole("dialog", { name: "Conversación e historial" });
  await expect(hilo.getByText("¿miras la solvencia técnica?")).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press("Escape");
  await expect(hilo).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: SEED_LICITACION.tituloRadar })).toBeVisible();
  await expect(campana(page, 1)).toBeVisible();

  // ── «Ver todas»: leídos y sin leer por separado ──────────────────────────
  await campana(page, 1).click();
  await ventana.getByRole("button", { name: "Ver todas", exact: true }).click();
  const bandeja = page.getByRole("dialog", { name: "Notificaciones" });
  await expect(bandeja.getByText("1–2 de 2")).toBeVisible();
  const filtro = bandeja.getByRole("group", { name: "Filtrar por lectura" });

  // El botón lleva la cuenta de sin leer en su nombre: «Sin leer 1».
  await filtro.getByRole("button", { name: "Sin leer 1", exact: true }).click();
  await expect(bandeja.getByText("1–1 de 1")).toBeVisible();
  await expect(bandeja.getByText(TITULO_ALERTA, { exact: true })).toBeVisible();

  await filtro.getByRole("button", { name: "Leídas", exact: true }).click();
  await expect(bandeja.getByText("1–1 de 1")).toBeVisible();
  await expect(bandeja.getByRole("link", { name: MENCION, exact: true })).toBeVisible();
  await expect(bandeja.getByText(TITULO_ALERTA, { exact: true })).toHaveCount(0);

  // ── Pausar la regla sin salir de la campana ──────────────────────────────
  await filtro.getByRole("button", { name: "Todas", exact: true }).click();
  const [pausa] = await Promise.all([
    page.waitForResponse(
      (respuesta) => /\/api\/v1\/watchlist\/rules\/\d+/.test(respuesta.url()) && respuesta.request().method() === "PUT",
    ),
    bandeja.getByRole("button", { name: `Silenciar esta regla: ${TITULO_ALERTA}` }).click(),
  ]);
  expect(pausa.status(), "PUT de la regla").toBe(200);
  expect(JSON.parse(pausa.request().postData() ?? "{}")).toMatchObject({ active: false, tecnologia: "ERP" });
  await expect(page.getByText("Regla en pausa: deja de avisarte")).toBeVisible();

  // ── «Marcar todo como leído» es una acción aparte ────────────────────────
  await bandeja.getByRole("button", { name: "Marcar todo como leído" }).click();
  await filtro.getByRole("button", { name: "Sin leer 0", exact: true }).click();
  await expect(bandeja.getByText("Lo tienes todo leído")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(campana(page, 0)).toBeVisible();

  // ── Y así sigue al volver: leída y con la regla en pausa ─────────────────
  await page.goto("/mi-watchlist");
  await expect(page.getByRole("heading", { name: /Nadie vigila ahora/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("switch", { name: `Avisos de ${REGLA}` })).not.toBeChecked();
  await expect(campana(page, 0)).toBeVisible();
});

/** El botón de la campana con *sinLeer* avisos por leer (`etiquetaCampana`). */
function campana(page: Page, sinLeer: number) {
  return page.getByRole("button", {
    name: sinLeer > 0 ? `Notificaciones (${sinLeer} sin leer)` : "Notificaciones",
    exact: true,
  });
}
