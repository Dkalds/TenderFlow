import type { Locator, Page } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, escribirPorApi, expect, test } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";
import { abrirOportunidadDelInspector, seleccionarFilaDelRadar } from "./radar-fila";

/**
 * Quien solo lee ve el trabajo del equipo y no se le ofrece cambiarlo.
 *
 * La API ya se lo rechaza; lo que se escapaba eran los botones, repartidos por
 * todas las pantallas, que acababan siempre en un error. El recorrido se hace dos
 * veces, antes y después de ascenderla: si un botón cambia de nombre, falla la
 * segunda en vez de quedarse la primera en verde sin mirar nada.
 */

// El inspector del Radar aparece en `xl`, justo el ancho por defecto del proyecto.
test.use({ viewport: { width: 1440, height: 900 } });

const DEL_EQUIPO = SEED_LICITACION.tituloRadar;
/** Otra en plazo, que nadie ha abierto. */
const SIN_ABRIR = { id: SEED_LICITACION.id, titulo: SEED_LICITACION.titulo };

test("con solo lectura ve lo del equipo sin botones para cambiarlo, y al ascenderla aparecen", async ({
  page,
  cuenta,
  companera,
}) => {
  // CU-12
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS * 2);
  const { api } = companera;
  const { id: equipo } = await escribirPorApi<{ id: number }>(api, "POST", "/organizations", {
    name: "Equipo que mira",
  });
  await escribirPorApi(api, "POST", `/organizations/${equipo}/members`, { email: cuenta.email, role: "viewer" });
  const { id: oportunidad } = await escribirPorApi<{ id: number }>(api, "POST", "/pursuits", {
    licitacion_id: SEED_LICITACION.radarId,
    organization_id: equipo,
  });

  await recorrer(page, oportunidad, false);
  await escribirPorApi(api, "PUT", `/organizations/${equipo}/members/${cuenta.userId}`, {
    user_id: cuenta.userId,
    role: "member",
  });
  await recorrer(page, oportunidad, true);
});

/** Pasa por cada pantalla: lo del equipo se ve siempre, y los botones, solo si *puede*. */
async function recorrer(page: Page, oportunidad: number, puede: boolean) {
  const seOfrece = (boton: Locator) => expect(boton).toHaveCount(puede ? 1 : 0);

  await page.goto("/radar");
  const fila = await seleccionarFilaDelRadar(page, SIN_ABRIR.titulo);
  await seOfrece(fila.getByRole("button", { name: `Descartar ${SIN_ABRIR.titulo}` }));
  // El inspector llega en un trozo aparte: sin él a la vista, su botón faltaría siempre.
  await expect(page.locator('[data-slot="radar-inspector-acciones"]')).toBeVisible();
  await seOfrece(abrirOportunidadDelInspector(page));

  await page.goto(`/detalle?lic=${SIN_ABRIR.id}`);
  const ficha = page.getByRole("complementary", { name: "Ficha de la licitación" });
  await expect(ficha.getByRole("heading", { name: SIN_ABRIR.titulo })).toBeVisible();
  await seOfrece(ficha.getByRole("button", { name: "Abrir oportunidad" }));

  await page.goto("/oportunidades");
  const columna = page.getByRole("region", { name: "Identificada", exact: true });
  await expect(columna.getByRole("link", { name: DEL_EQUIPO })).toBeVisible();
  await seOfrece(columna.getByRole("button", { name: `: ${DEL_EQUIPO}` }));

  await page.goto(`/oportunidades/${oportunidad}`);
  await expect(page.getByRole("heading", { level: 1, name: DEL_EQUIPO })).toBeVisible();
  await seOfrece(page.getByRole("button", { name: "Empezar a cualificar" }));
}
