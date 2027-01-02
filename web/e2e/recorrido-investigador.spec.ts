import { test, expect, type Page } from "./base";

/**
 * El Investigador de punta a punta: una frase escrita como se habla, lo que se
 * entendió de ella, quitar un filtro sin perder el resto, la vuelta a «el texto
 * tal cual» y la alerta, que tiene que avisar de lo mismo que la lista enseña.
 *
 * Solo lee: la regla se deja en el formulario sin guardar, así que basta con
 * la sesión de demo (guardarla es `recorrido-alerta.spec.ts`).
 */

const ORGANO = "Ayuntamiento de Bilbao";
/** Sin tildes a propósito: el seed escribe «gestión», y tiene que casar. */
const FRASE = `plataforma de gestion del ${ORGANO}`;
/** SEED-2026-008, de ese órgano y en plazo: la alerta calla lo que ya cerró. */
const DEL_ORGANO = "Implantación de sistema ERP para gestión municipal";
/** SEED-2026-002: casa con el texto, pero es de la Junta de Andalucía. */
const DE_OTRO_ORGANO = "Desarrollo y mantenimiento de plataforma de gestión documental";

async function buscar(page: Page, frase: string) {
  const [respuesta] = await Promise.all([
    page.waitForResponse(
      (candidata) => candidata.url().includes("/api/v1/search/semantic") && candidata.request().method() === "POST",
    ),
    (async () => {
      // El formulario del Investigador: la barra de arriba tiene otro «Buscar» (⌘K).
      const formulario = page.getByRole("search");
      await formulario.getByRole("textbox", { name: "Busca o pregunta" }).fill(frase);
      await formulario.getByRole("button", { name: "Buscar", exact: true }).click();
    })(),
  ]);
  expect(respuesta.status(), "POST /search/semantic").toBe(200);
}

test("una frase con órgano filtra, se puede buscar tal cual y se convierte en alerta", async ({ page }) => {
  // CU-23
  await page.goto("/investigador");
  await buscar(page, FRASE);

  // ── Lo que se entendió ───────────────────────────────────────────────────
  await expect(page.getByText(`Órgano: ${ORGANO}`)).toBeVisible();
  // El título llega troceado en tramos resaltados: se busca por el nombre
  // accesible del enlace, que los une.
  await expect(page.getByRole("link", { name: DEL_ORGANO })).toBeVisible();
  await expect(page.getByRole("link", { name: DE_OTRO_ORGANO })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "1 anuncio con todas tus palabras" })).toBeVisible();

  // ── Quitar un filtro no quita la frase ───────────────────────────────────
  const [sinOrgano] = await Promise.all([
    page.waitForResponse((candidata) => candidata.url().includes("/api/v1/search/semantic")),
    page.getByRole("button", { name: `Quitar el filtro «Órgano: ${ORGANO}»` }).click(),
  ]);
  expect(sinOrgano.status()).toBe(200);
  await expect(page.getByRole("link", { name: DE_OTRO_ORGANO })).toBeVisible();
  await expect(page).toHaveURL(/sin=organo/);
  await page.getByRole("button", { name: "Recuperar los quitados" }).click();
  await expect(page.getByRole("link", { name: DE_OTRO_ORGANO })).toHaveCount(0);

  // ── El texto tal cual: sin el filtro, sale el del otro órgano ───────────
  const [talCual] = await Promise.all([
    page.waitForResponse((candidata) => candidata.url().includes("/api/v1/search/semantic")),
    page.getByRole("button", { name: "Buscar el texto tal cual" }).click(),
  ]);
  expect(talCual.status()).toBe(200);
  await expect(page.getByRole("link", { name: DE_OTRO_ORGANO })).toBeVisible();
  await expect(page.getByRole("link", { name: DEL_ORGANO })).toBeVisible();
  await expect(page).toHaveURL(/tal_cual/);

  // ── La alerta lleva lo entendido ─────────────────────────────────────────
  // La búsqueda interpretada ya está en caché: volver a ella no pide nada.
  await page.getByRole("button", { name: "Volver a leerlos" }).click();
  await expect(page.getByText(`Órgano: ${ORGANO}`)).toBeVisible();
  await expect(page.getByRole("link", { name: DE_OTRO_ORGANO })).toHaveCount(0);
  // nuqs agrupa los cambios de URL muy seguidos: si escribe el último con la
  // navegación del enlace ya en curso, Next la descarta. Nadie pulsa tan deprisa.
  await expect(page).not.toHaveURL(/tal_cual/);
  await page.getByRole("link", { name: "Crear alerta" }).click();
  await expect(page).toHaveURL(/\/mi-watchlist\?prefill=/);
  await expect(page.getByRole("textbox", { name: "Palabra clave" })).toHaveValue("plataforma gestion");
  await expect(page.getByText("Además filtra por")).toBeVisible();
  await expect(page.getByText(`Órgano: ${ORGANO}`)).toBeVisible();
  // «plataforma gestion» no aparece seguido en ningún anuncio: cuando la alerta
  // buscaba la frase literal y la lista las palabras, se creaba muda.
  await page.getByRole("button", { name: "Ver cuántas alertas daría" }).click();
  await expect(page.getByText("1 licitación(es) coincidirían hoy")).toBeVisible();
});

test("en blanco, una tecnología del dibujo empieza la frase y la búsqueda se repite desde las recientes", async ({
  page,
}) => {
  // CU-23
  await page.goto("/investigador");
  await page.getByRole("button", { name: /^ERP \(genérico\)/ }).click();
  const caja = page.getByRole("search").getByRole("textbox", { name: "Busca o pregunta" });
  // No busca hasta que se envía.
  await expect(caja).toHaveValue("ERP");
  await expect(page).toHaveURL(/\/investigador$/);

  await buscar(page, "ERP");
  await expect(page.getByRole("link", { name: DEL_ORGANO })).toBeVisible();
  await page.getByRole("button", { name: "Nueva búsqueda" }).click();
  await expect(caja).toHaveValue("");
  await expect(page.getByRole("heading", { name: "Búsquedas recientes" })).toBeVisible();
  await page.getByRole("button", { name: "ERP", exact: true }).click();
  await expect(page).toHaveURL(/consulta=ERP/);
  await expect(page.getByRole("link", { name: DEL_ORGANO })).toBeVisible();
});

test("la provincia y el importe máximo de la frase viajan a la alerta", async ({ page }) => {
  // CU-23
  await page.goto("/investigador");
  await buscar(page, "sistema ERP en Vizcaya hasta 900.000 euros");
  await expect(page.getByRole("link", { name: DEL_ORGANO })).toBeVisible();
  await expect(page.getByText(/Una alerta no guarda/)).toHaveCount(0);

  await page.getByRole("link", { name: "Crear alerta" }).click();
  // Se escribe «Vizcaya» y se guarda el nombre del catálogo.
  await expect(page.getByText("Provincia: Bizkaia")).toBeVisible();
  await expect(page.getByText(/^Hasta 900\.000/)).toBeVisible();
  // También abriendo el enlace de cero: el HTML del servidor trae el botón desactivado.
  await page.reload();
  await expect(page.getByRole("button", { name: "Añadir regla" })).toBeEnabled();
  await page.getByRole("button", { name: "Ver cuántas alertas daría" }).click();
  await expect(page.getByText("1 licitación(es) coincidirían hoy")).toBeVisible();
});
