import type { Page, Response } from "@playwright/test";
import { test, expect } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";
import { abrirOportunidadDelInspector, seleccionarFilaDelRadar } from "./radar-fila";

/**
 * Una oportunidad, del Radar a la oferta en preparación, por la consola.
 *
 * Los tests de escenario de la API ya recorren el embudo entero; lo que no
 * veía nadie es que la **pantalla** deje hacerlo: que el botón de la fila cree
 * la oportunidad, que la ficha ofrezca el único paso posible en cada fase, que
 * la decisión se pueda escribir donde se toma y que la tarea apuntada en la
 * Agenda siga hecha al volver.
 *
 * Con cuenta desechable: abrir una oportunidad le cambia el tablero, la Agenda
 * y la campana a toda la organización de quien la abre.
 */

// A 1440 px el inspector de la Agenda está en pantalla seguro: aparece en
// `xl` (1280 px), que es justo el ancho por defecto del proyecto, y con el
// ancho clavado en el umbral basta un cambio de un píxel para quedarse sin él.
test.use({ viewport: { width: 1440, height: 900 } });

const TITULO = SEED_LICITACION.tituloRadar;
const MOTIVO = "Encaja con la práctica de ERP y el plazo da para preparar la oferta.";
const MOTIVO_ENCAJE = "Es la línea de negocio principal del equipo.";
const TAREA = "Pedir el certificado de solvencia técnica";

test("una oportunidad va del Radar a la oferta en preparación, con sus cinco vistas, su decisión y su tarea", async ({
  page,
}) => {
  // CU-05 CU-06 CU-07
  //
  // El presupuesto por defecto (30 s) se queda corto para un runner lento:
  // son cuatro pantallas y siete escrituras contra Postgres, cada una con su
  // relectura.
  test.setTimeout(120_000);

  // ── Del expediente a la oportunidad ──────────────────────────────────────
  await page.goto("/radar");
  await seleccionarFilaDelRadar(page, TITULO);
  const alta = await escritura(page, "POST", /\/api\/v1\/pursuits(\?|$)/, () =>
    abrirOportunidadDelInspector(page).click(),
  );
  expect(alta.status(), "POST /pursuits").toBe(201);

  // Abrirla lleva a su ficha, que nace en la primera fase.
  await page.waitForURL(/\/oportunidades\/\d+$/);
  const rutaFicha = new URL(page.url()).pathname;
  await expect(page.getByRole("heading", { level: 1, name: TITULO })).toBeVisible();
  await esperarFase(page, "Identificada");

  // ── Cada parte tiene su vista, y ninguna se queda en blanco ──────────────
  // El expediente del seed no tiene el pliego leído: Encaje tiene que decirlo.
  for (const [vista, frase] of [
    ["Encaje", /pliego/i],
    ["Precio", /oferta/i],
    ["Oferta", /pliego/i],
    // Ni publica lo que dura.
    ["Expediente", /No dice cuánto dura/],
  ] as const) {
    await page.getByRole("tab", { name: new RegExp(`^${vista}\\b`) }).click();
    await expect(page).toHaveURL(new RegExp(`[?&]tab=${vista.toLowerCase()}\\b`));
    await expect(page.getByRole("tabpanel").getByRole("heading", { level: 2 }).first()).toHaveText(frase);
  }
  await page.getByRole("tab", { name: /^Resumen\b/ }).click();
  await esperarFase(page, "Identificada");

  // ── Está en el tablero, en su columna ────────────────────────────────────
  await page.getByRole("link", { name: "Volver a Oportunidades" }).click();
  await page.waitForURL(/\/oportunidades$/);
  const columna = page.getByRole("region", { name: "Identificada", exact: true });
  await columna.getByRole("link", { name: TITULO }).click();
  await page.waitForURL((url) => url.pathname === rutaFicha);

  // ── El embudo, paso a paso ───────────────────────────────────────────────
  await avanzar(page, "Empezar a cualificar", "En cualificación");
  await avanzar(page, "Llevar a decisión", "Decisión");

  // Sin decisión no hay oferta: en esta fase solo se ofrece decidir.
  const go = page.getByRole("button", { name: "Go", exact: true });
  await expect(go).toBeEnabled();
  await expect(page.getByRole("button", { name: "No-Go", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Empezar la oferta" })).toHaveCount(0);

  // ── Un criterio puntuado, con su motivo ──────────────────────────────────
  // Sin nada puntuado no sale nada; con un criterio en 4 sale Go, y es
  // provisional porque se calculó sobre uno de cinco.
  const criterios = page.getByRole("region", { name: "Para decidir" });
  await expect(criterios.getByText("Puntúa al menos un criterio para ver qué sale.")).toBeVisible();
  const puntuada = await escritura(page, "PUT", /\/api\/v1\/pursuits\/\d+\/go-no-go/, () =>
    criterios
      .getByRole("group", { name: "Puntuación de «Encaje estratégico»" })
      .getByRole("button", { name: "4 de 5" })
      .click(),
  );
  expect(puntuada.status(), "PUT de la puntuación").toBe(200);
  await criterios.getByRole("button", { name: "Anotar el motivo de «Encaje estratégico»" }).click();
  await criterios.getByLabel("Motivo de «Encaje estratégico»").fill(MOTIVO_ENCAJE);
  const anotada = await escritura(page, "PUT", /\/api\/v1\/pursuits\/\d+\/go-no-go/, () =>
    criterios.getByRole("button", { name: "Guardar", exact: true }).click(),
  );
  expect(anotada.status(), "PUT del motivo").toBe(200);
  expect(JSON.parse(anotada.request().postData() ?? "{}")).toMatchObject({
    criterio: "encaje",
    puntuacion: 4,
    motivo: MOTIVO_ENCAJE,
  });
  await expect(criterios.getByText("Sale Go", { exact: true })).toBeVisible();
  await expect(criterios.getByText(/^Provisional: 1 de 5 criterios puntuados\./)).toBeVisible();

  // ── La decisión, con su motivo: con el Go ya se prepara la oferta ────────
  await go.click();
  const decision = page.getByRole("dialog", { name: "Go", exact: true });
  // El Go sin motivo tampoco se guarda.
  const guardarDecision = decision.getByRole("button", { name: "Guardar decisión" });
  await expect(guardarDecision).toBeDisabled();
  await decision.getByLabel("Motivo de la decisión").fill(MOTIVO);
  const decidida = await escritura(page, "PATCH", rutaApi(rutaFicha), () => guardarDecision.click());
  expect(decidida.status(), "PATCH de la decisión").toBe(200);
  expect(JSON.parse(decidida.request().postData() ?? "{}")).toMatchObject({
    decision: "go",
    decision_reason: MOTIVO,
    status: "preparing",
  });
  await esperarFase(page, "Preparando oferta");

  // ── En la Agenda, su día sale abierto con su ficha ───────────────────────
  // Es lo único de esta cuenta con fecha, así que se entra por él.
  await page.goto("/mi-pipeline");
  const dias = page.getByRole("list", { name: "Días" });
  await expect(dias.getByRole("article", { name: TITULO })).toBeVisible({ timeout: 20_000 });
  await expect(dias.getByRole("button", { expanded: true })).toHaveCount(1);

  // ── Una tarea para preparar la oferta, en la lista ───────────────────────
  await page.getByRole("button", { name: "Ver en lista" }).click();
  await expect(page).toHaveURL(/\/mi-pipeline\?lista=1$/);
  const detalle = await abrirEnAgenda(page);
  await detalle.getByRole("textbox", { name: "Nueva tarea", exact: true }).fill(TAREA);
  const creada = await escritura(page, "POST", /\/api\/v1\/pursuits\/\d+\/tasks/, () =>
    detalle.getByRole("button", { name: "Añadir", exact: true }).click(),
  );
  expect(creada.status(), "POST de la tarea").toBe(201);

  const casilla = detalle.getByRole("checkbox", { name: TAREA });
  await expect(casilla).not.toBeChecked();
  const cerrada = await escritura(page, "PATCH", /\/api\/v1\/pursuits\/\d+\/tasks\/\d+/, () => casilla.click());
  expect(cerrada.status(), "PATCH de la tarea").toBe(200);
  await expect(casilla).toBeChecked();

  // ── Todo sigue ahí tras recargar ─────────────────────────────────────────
  await page.reload();
  const detalleTrasRecarga = await abrirEnAgenda(page);
  await expect(detalleTrasRecarga.getByRole("checkbox", { name: TAREA })).toBeChecked();

  await page.goto(rutaFicha);
  await esperarFase(page, "Preparando oferta");
  const decisionGuardada = page.getByRole("region", { name: "Con qué se decidió" });
  await expect(decisionGuardada.getByText(MOTIVO)).toBeVisible();
  await expect(decisionGuardada.getByText(/^Go, \d/)).toBeVisible();

  // Y en el tablero cambió de columna: ya no está donde nació.
  await page.goto("/oportunidades");
  await expect(
    page.getByRole("region", { name: "Preparando oferta", exact: true }).getByRole("link", { name: TITULO }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Identificada", exact: true }).getByRole("link", { name: TITULO }),
  ).toHaveCount(0);

  // ── Presentarla pregunta antes: no tiene vuelta atrás ────────────────────
  await page.goto(rutaFicha);
  await esperarFase(page, "Preparando oferta");
  await page.getByRole("button", { name: "Marcar presentada" }).first().click();
  const dialogo = page.getByRole("dialog", { name: "¿Marcar como presentada?" });
  await expect(dialogo.getByText("Oferta prevista con el precio final")).toBeVisible();
  await expect(dialogo.getByLabel("Presentada el")).not.toHaveValue("");
  const presentada = await escritura(page, "PATCH", rutaApi(rutaFicha), () =>
    dialogo.getByRole("button", { name: "Marcar presentada" }).click(),
  );
  expect(presentada.status(), "PATCH de «Marcar presentada»").toBe(200);
  await expect(dialogo).toHaveCount(0);
  await esperarFase(page, "Presentada");
});

test("el comité ve la oportunidad a pantalla completa y decide sin salir de ella", async ({ page }) => {
  // CU-40
  test.setTimeout(60_000);
  await page.goto("/radar");
  await seleccionarFilaDelRadar(page, TITULO);
  await abrirOportunidadDelInspector(page).click();
  await page.waitForURL(/\/oportunidades\/\d+$/);
  const rutaFicha = new URL(page.url()).pathname;

  const menu = page.getByRole("button", { name: "Más acciones" });
  await menu.click();
  await page.getByRole("menuitem", { name: "Presentar al comité" }).click();
  const sala = page.getByRole("dialog", { name: TITULO });
  await expect(sala.getByText("¿Se cumple lo que pide?")).toBeVisible();
  await expect(sala.getByText("¿Contra quién?")).toBeVisible();
  await expect(sala.getByText("¿A qué precio?")).toBeVisible();
  await expect(sala.getByText("No se pudo cargar")).toHaveCount(0);

  // El editor de la decisión es un popover: vive fuera del diálogo en el DOM.
  await sala.getByRole("button", { name: "Decidir ahora" }).click();
  await page.getByRole("button", { name: "GO", exact: true }).last().click();
  await page.getByLabel("Motivo de la decisión").last().fill(MOTIVO);
  const decidida = await escritura(page, "PATCH", rutaApi(rutaFicha), () =>
    page.getByRole("button", { name: "Guardar decisión" }).last().click(),
  );
  expect(decidida.status(), "PATCH de la decisión").toBe(200);
  await expect(sala.getByText(MOTIVO)).toBeVisible();
  await expect(sala.getByRole("button", { name: "Decidir ahora" })).toHaveCount(0);

  await page.keyboard.press("Escape");
  await expect(sala).toHaveCount(0);
  await expect(menu).toBeFocused();
  await esperarFase(page, "Preparando oferta");
});

/** `/oportunidades/7` → la ruta de la API que escribe esa oportunidad. */
function rutaApi(rutaFicha: string): RegExp {
  const id = rutaFicha.split("/").pop();
  return new RegExp(`/api/v1/pursuits/${id}(\\?|$)`);
}

/**
 * Lanza *accion* y devuelve la respuesta de la escritura que provoca.
 *
 * Se espera a la respuesta y no a un aviso en pantalla: el aviso dura unos
 * segundos y dice lo mismo para dos cosas distintas («Decisión guardada»).
 */
async function escritura(
  page: Page,
  metodo: "POST" | "PUT" | "PATCH",
  ruta: RegExp,
  accion: () => Promise<void>,
): Promise<Response> {
  const [respuesta] = await Promise.all([
    page.waitForResponse((candidata) => candidata.request().method() === metodo && ruta.test(candidata.url())),
    accion(),
  ]);
  return respuesta;
}

/** La fase en la que la ficha dice estar: la marcada en el río, que además lleva su fecha o su detalle. */
async function esperarFase(page: Page, fase: string): Promise<void> {
  await expect(
    page.getByRole("navigation", { name: "Fase de la oportunidad" }).locator('[aria-current="step"]'),
  ).toContainText(fase, { timeout: 15_000 });
}

/**
 * Pulsa el único paso que la ficha ofrece y espera a verla en la fase nueva.
 *
 * Esperar a la fase no es cortesía: cada PATCH lleva `expected_version`, y el
 * siguiente botón pulsado antes de que la ficha tenga la versión nueva
 * recibiría un 409 de «alguien del equipo la cambió».
 */
async function avanzar(page: Page, boton: string, fase: string): Promise<void> {
  const movida = await escritura(page, "PATCH", /\/api\/v1\/pursuits\/\d+(\?|$)/, () =>
    page.getByRole("button", { name: boton, exact: true }).click(),
  );
  expect(movida.status(), `PATCH de «${boton}»`).toBe(200);
  await esperarFase(page, fase);
}

/** Selecciona la oportunidad en la Agenda y devuelve su panel de detalle. */
async function abrirEnAgenda(page: Page) {
  // El nombre de la fila empieza por la clase de compromiso y su título; lo
  // que sigue (aviso, fase, fecha) cambia con el calendario.
  const fila = page.getByRole("button", { name: new RegExp(`^Oportunidad: ${TITULO}`) });
  await expect(fila, "la oportunidad no aparece en la Agenda").toBeVisible({ timeout: 20_000 });
  await fila.click();
  const detalle = page.getByRole("complementary", { name: "Detalle del compromiso" });
  await expect(detalle.getByRole("heading", { name: TITULO })).toBeVisible();
  return detalle;
}
