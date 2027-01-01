import { test, expect } from "@playwright/test";
import { SEED_ADJUDICATARIAS } from "./fixtures";

/**
 * Competencia: quién gana, qué responde cada pregunta y el resumen de una empresa.
 *
 * Con la sesión del proyecto (el usuario del seed) y no con una cuenta
 * desechable: el recorrido solo lee. Elegir una empresa no escribe nada —es
 * estado de la pantalla, ni siquiera va a la URL—, así que no hay nada que aislar.
 *
 * El seed trae tres adjudicaciones y ningún maestro de empresas. Por eso el
 * resumen que se abre es el de una adjudicataria «sin identidad»: sus cifras
 * del ámbito y la salida a Empresas, sin qué se le acaba, cómo le ha ido contra ti
 * ni análisis completo, que piden una empresa resuelta. Lo que se afirma es lo
 * que hay.
 */

// La pantalla quita la forma jurídica: «SecureTech Solutions». El mapa y los titulares
// usan además la marca a secas: «SecureTech».
const [PRIMERA, SEGUNDA] = SEED_ADJUDICATARIAS.map((nombre) => nombre.replace(/ S\.[AL]\.$/, ""));
const MARCAS = ["Servidores Ibéricos", "SecureTech", "CertISO"] as const;

test("el mapa dice quién gana, y al pulsar una empresa enseña su resumen", async ({ page }) => {
  // CU-18
  await page.goto("/competencia");

  // ── De un vistazo ────────────────────────────────────────────────────────
  const portada = page.getByRole("region", { name: "El mapa de tu competencia" });
  await expect(portada.getByRole("heading", { level: 2 })).toContainText(`${MARCAS[0]} se lleva`, { timeout: 20_000 });
  const mapa = portada.getByRole("group", { name: /^Mapa de la competencia/ });
  for (const empresa of MARCAS) {
    await expect(mapa.getByRole("button", { name: new RegExp(`^${empresa}: 1 contrato`) })).toBeVisible();
  }

  // Otra pregunta cambia la respuesta, no la pantalla.
  const pregunta = portada.getByRole("button", { name: /^Quién baja más y menos/ });
  await pregunta.click();
  await expect(pregunta).toHaveAttribute("aria-pressed", "true");
  await expect(portada.getByRole("heading", { level: 2 })).toContainText("Todavía no hay bajas suficientes");

  // ── El resumen: abre con la primera y cambia con la que se pulsa ─────────
  const resumen = page.getByRole("complementary", { name: "Resumen de la empresa elegida" });
  await expect(resumen.getByRole("heading", { level: 3, name: PRIMERA })).toBeVisible();

  const todas = page.getByRole("region", { name: "Las 3 empresas que ganan aquí" });
  await todas.getByRole("button", { name: SEGUNDA, exact: true }).click();
  await expect(resumen.getByRole("heading", { level: 3, name: SEGUNDA })).toBeVisible();
  await expect(resumen.getByText(/^N\.º 2 de 3 por importe/)).toBeVisible();
  await expect(resumen.getByText("Adjudicado", { exact: true })).toBeVisible();
  // Empresas es una vista de este mismo espacio desde 2026-10.
  await expect(resumen.getByRole("link", { name: "Buscarla en Empresas" })).toHaveAttribute(
    "href",
    `/competencia?vista=empresas&q=${encodeURIComponent(SEED_ADJUDICATARIAS[1])}`,
  );

  // ── Frente a otra ────────────────────────────────────────────────────────
  await resumen.getByRole("button", { name: "Comparar" }).click();
  await mapa.getByRole("button", { name: new RegExp(`^${MARCAS[2]}: `) }).click();
  await expect(resumen.getByRole("table")).toContainText(MARCAS[2]);
});
