import { readFile } from "node:fs/promises";
import type { Page, Response } from "@playwright/test";
import { enElBackend } from "./backend";
import { PRESUPUESTO_RECORRIDO_MS, expect, test } from "./cuenta-desechable";

/**
 * Decidir desde la ficha si se presenta (CU-35).
 *
 * La ficha completa de un expediente del seed que publica un requisito de
 * solvencia por encima del tope legal (`scripts/seed_dev.py`, SEED-2026-014).
 * Entre la primera visita y la segunda el órgano amplía el plazo: lo escribe
 * la ingesta (`backend.ts`, por el mismo `upsert_licitaciones_with_history`
 * que el seed), no una persona.
 *
 * Con cuenta desechable: la «última visita» y la oportunidad son suyas.
 */

test.use({ viewport: { width: 1440, height: 900 } });

const ID = "SEED-2026-014";
const TITULO = "Solución de backup y recuperación ante desastres";
const FICHA = `/detalle?lic=${ID}&ficha=completa`;
const FRANJA = "Ha cambiado desde tu última visita";

/** Lo que hace la ingesta cuando el órgano mueve el plazo: el mismo expediente del seed, con otra fecha límite. */
const AMPLIAR_PLAZO = `
import sys
from scripts.seed_dev import _SAMPLE_LICITACIONES, _build_licitacion
from db.upsert import upsert_licitaciones_with_history
datos = next(d for d in _SAMPLE_LICITACIONES if d["id_externo"] == sys.argv[1])
upsert_licitaciones_with_history([_build_licitacion({**datos, "fecha_limite": sys.argv[2]})], "seed")
`;

test("la ficha dice qué cambió, qué se cumple y qué revisar, y desde ella se abre la oportunidad y se baja el dossier", async ({
  page,
}) => {
  // CU-35
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS * 2);

  // ── Primera visita: nada con qué comparar, así que no hay franja ─────────
  await abrirFicha(page);
  await expect(page.getByRole("region", { name: FRANJA })).toHaveCount(0);

  // ── Requisitos: lo desconocido no cuenta como cumplido ───────────────────
  const cumplo = page.getByRole("region", { name: "¿Cumples lo que piden?" });
  await expect(cumplo.getByRole("status")).toHaveText("Todavía no se puede contrastar el requisito.");
  await expect(cumplo.getByText("Sin contrastar es una pregunta abierta, no un no.", { exact: false })).toBeVisible();

  // Cada requisito dice por qué no se pudo contrastar.
  const requisitos = page.getByRole("region", { name: "Requisitos", exact: true });
  const sinContrastar = requisitos.getByRole("listitem").filter({ hasText: "Sin contrastar" });
  await expect(sinContrastar).toHaveCount(1);
  await expect(sinContrastar).toContainText("La organización no ha declarado su facturación anual.");
  // Y la condición publicada que conviene revisar, con lo publicado y su artículo.
  // Lo que el anuncio no trae conserva su apartado y dice que falta.
  for (const apartado of ["Lotes", "Criterios de adjudicación", "Garantías"]) {
    await expect(requisitos.getByRole("heading", { name: apartado, exact: true })).toBeVisible();
  }
  const indicio = requisitos.getByRole("note");
  await expect(indicio.getByText("Volumen de negocios por encima del tope legal")).toBeVisible();
  await expect(
    indicio.getByText(
      "Pide 460.000 € de volumen anual de negocios, 2,0 veces el valor estimado del contrato (230.000 €).",
    ),
  ).toBeVisible();
  await expect(indicio.getByText(/^Art\. 87\.1\.a\) LCSP/)).toBeVisible();
  await expect(indicio.getByText(/^Son indicios/)).toBeVisible();

  // ── El guion se alcanza desde la cabecera, y llegar a él no genera nada ──
  await page.getByRole("link", { name: "Guion de la oferta" }).click();
  await expect(page).toHaveURL(/#ficha-guion$/);
  await expect(page.getByRole("heading", { name: "Guion de la oferta técnica" })).toBeInViewport();

  // ── Competencia: sin NIF no hay ceros. La cuenta solo tiene la organización
  // personal, que no lo declara: el enlace lleva a crear la de equipo.
  const historial = page.getByRole("region", { name: "Tu historial aquí" });
  await expect(historial.getByText("Declara el NIF de tu organización")).toBeVisible();
  await expect(
    historial.getByRole("link", { name: "Crear una organización de equipo para declararlo" }),
  ).toHaveAttribute("href", "/equipo?tab=organizacion#nueva-organizacion");
  // El órgano lleva a su perfil en Mercado.
  await expect(page.getByRole("article").getByRole("link", { name: "Gobierno de Canarias" })).toHaveAttribute(
    "href",
    "/mercado?vista=organos&organo_q=Gobierno%20de%20Canarias",
  );

  // ── El órgano amplía el plazo; la siguiente visita lo cuenta ─────────────
  const ficha = await page.request.get(`/api/v1/licitaciones/${ID}`);
  expect(ficha.ok(), `GET /licitaciones/${ID}`).toBe(true);
  const { fecha_limite: plazo } = (await ficha.json()) as { fecha_limite: string };
  const ampliado = new Date(Date.parse(plazo) + 7 * 86_400_000).toISOString().slice(0, 10);
  enElBackend(AMPLIAR_PLAZO, ID, ampliado);

  await abrirFicha(page);
  const franja = page.getByRole("region", { name: new RegExp(`^${FRANJA}`) });
  await expect(franja).toBeVisible();
  await expect(franja.getByRole("listitem")).toHaveCount(1);
  // Lleva a la sección donde se ve el plazo, y dice cuándo cerraba antes.
  const cambio = franja.getByRole("link", { name: /^Plazo ampliado al / });
  await expect(cambio).toHaveAttribute("href", "#ficha-resumen");
  await expect(franja.getByRole("listitem")).toContainText("Antes cerraba el");

  // ── El dossier de decisión, en PDF ───────────────────────────────────────
  const [descarga] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Dossier PDF" }).click(),
  ]);
  expect(descarga.suggestedFilename()).toMatch(/\.pdf$/);
  const pdf = await readFile(await descarga.path());
  expect(pdf.subarray(0, 4).toString("latin1"), "el dossier no es un PDF").toBe("%PDF");

  // ── Abrir la oportunidad, y volver a ella sin duplicarla ─────────────────
  const [alta] = await Promise.all([
    page.waitForResponse(
      (respuesta) => /\/api\/v1\/pursuits(\?|$)/.test(respuesta.url()) && respuesta.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Abrir oportunidad" }).click(),
  ]);
  expect(alta.status(), "POST /pursuits").toBe(201);
  await page.waitForURL(/\/oportunidades\/\d+$/);
  const rutaOportunidad = new URL(page.url()).pathname;
  await expect(page.getByRole("heading", { level: 1, name: TITULO })).toBeVisible();

  await abrirFicha(page);
  const ver = page.getByRole("link", { name: "Ver oportunidad" });
  await expect(ver).toHaveAttribute("href", rutaOportunidad);
  await expect(page.getByRole("button", { name: "Abrir oportunidad" })).toHaveCount(0);
  await ver.click();
  await page.waitForURL((url) => url.pathname === rutaOportunidad);

  await page.goto("/oportunidades");
  await expect(page.getByRole("main").getByRole("link", { name: TITULO, exact: true })).toHaveCount(1, {
    timeout: 20_000,
  });
});

/**
 * Abre la ficha completa y espera a que registre la visita: lo que la ingesta
 * cambie después cuenta como novedad de la siguiente.
 */
async function abrirFicha(page: Page): Promise<Response> {
  const [visita] = await Promise.all([
    page.waitForResponse(
      (respuesta) =>
        respuesta.url().includes(`/api/v1/licitaciones/${ID}/visita`) && respuesta.request().method() === "POST",
    ),
    page.goto(FICHA),
  ]);
  expect(visita.status(), "POST de la visita").toBe(200);
  await expect(page.getByRole("heading", { level: 2, name: TITULO })).toBeVisible({ timeout: 20_000 });
  return visita;
}
