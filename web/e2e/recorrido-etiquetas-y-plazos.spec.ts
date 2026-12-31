import type { Locator, Page } from "@playwright/test";
import { PRESUPUESTO_RECORRIDO_MS, escribirPorApi, expect, formarEquipo, test } from "./cuenta-desechable";

/**
 * Acotar Detalle y el tablero por etiqueta, responsable y plazo (CU-28).
 *
 * El escenario de la API (`tests/test_escenario_ficha_y_filtros.py`) ya prueba
 * que el servidor filtra el conjunto entero; aquí se prueba que la pantalla
 * manda cada control al servidor (la consulta lleva el filtro, y el total es
 * el que responde) y enseña lo que vuelve, con su total.
 *
 * Lo que se filtra se prepara por la API: dos personas en un equipo (sin una
 * segunda no hay responsable que elegir), dos etiquetas y cuatro
 * oportunidades. Los expedientes son del seed, con el plazo relativo a hoy
 * (`scripts/seed_dev.py::_dia`), así que la cuenta por plazo no caduca.
 */

// Las columnas del tablero caben sin desplazarse a partir de `xl`.
test.use({ viewport: { width: 1440, height: 900 } });

/** Expedientes del seed y su plazo de presentación respecto a hoy. */
const VENCIDO = "Servicios de ciberseguridad y auditoría de sistemas"; // SEED-2026-004, hace 5 días
const EN_10_DIAS = "Suministro de equipos informáticos para administración pública"; // SEED-2026-001
const EN_20_DIAS = "Consultoría de transformación digital y cloud"; // SEED-2026-003
const EN_41_DIAS = "Plataforma de videoconferencia y colaboración remota"; // SEED-2026-012

test("Detalle y el tablero se acotan por etiqueta, responsable, plazo y texto, con el total del conjunto filtrado", async ({
  page,
  companera,
}) => {
  // CU-28
  test.setTimeout(PRESUPUESTO_RECORRIDO_MS * 2);

  // ── Preparación: el equipo, sus etiquetas y sus oportunidades ────────────
  const oid = await formarEquipo(page.request, companera, "Equipo CU-28");
  const etiqueta = async (nombre: string, color: string) =>
    (await escribirPorApi<{ id: number }>(page.request, "POST", `/etiquetas?organization_id=${oid}`, { nombre, color }))
      .id;
  const aplicar = (etiquetaId: number, objetoTipo: "favorito" | "oportunidad", objetoId: string) =>
    escribirPorApi(page.request, "POST", `/etiquetas/aplicar?organization_id=${oid}`, {
      etiqueta_id: etiquetaId,
      objeto_tipo: objetoTipo,
      objeto_id: objetoId,
    });

  const q4 = await etiqueta("Q4", "#2563eb");
  await aplicar(q4, "favorito", "SEED-2026-001");
  await aplicar(q4, "favorito", "SEED-2026-012");

  const abrir = async (licitacionId: string, responsable?: number) =>
    String(
      (
        await escribirPorApi<{ id: number }>(page.request, "POST", "/pursuits", {
          licitacion_id: licitacionId,
          organization_id: oid,
          ...(responsable ? { responsible_user_id: responsable } : {}),
        })
      ).id,
    );
  await abrir("SEED-2026-004");
  const enDiez = await abrir("SEED-2026-001");
  await abrir("SEED-2026-003", companera.userId);
  const enCuarentaYUno = await abrir("SEED-2026-012");
  const prioritaria = await etiqueta("Prioritaria", "#dc2626");
  await aplicar(prioritaria, "oportunidad", enDiez);
  await aplicar(prioritaria, "oportunidad", enCuarentaYUno);

  // ── Licitaciones: lo etiquetado «Q4», con su total ───────────────────────
  await page.goto("/detalle");
  const titular = page.getByRole("heading", { level: 1 });
  await expect(titular).toHaveText(/^12 licitaciones abiertas/, { timeout: 20_000 });

  // Quién lleva la etiqueta lo dice el servidor: la lista no lo trae.
  await alServidor(page, "/api/v1/licitaciones/cursor", { etiqueta: String(q4) }, async () => {
    await page.getByRole("button", { name: "Añadir filtro" }).click();
    await page.getByRole("button", { name: "Etiqueta" }).click();
    await page.getByRole("button", { name: "Q4" }).click();
  });
  await page.keyboard.press("Escape");
  // El total es el del conjunto etiquetado, no el de lo que está en plazo.
  await expect(titular).toHaveText(/^2 licitaciones abiertas/);
  await expect(page.getByRole("checkbox", { name: `Seleccionar ${EN_10_DIAS}` })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: `Seleccionar ${EN_41_DIAS}` })).toBeVisible();

  // Y se cruza con lo que se escribe, que entra entero en la URL.
  await page.getByRole("searchbox", { name: "Filtrar escribiendo" }).fill("cierra en 15 días");
  await page.keyboard.press("Enter");
  await expect(titular).toHaveText(/^1 licitación abierta/);
  await expect(page).toHaveURL(new RegExp(`etiqueta=${q4}&cierre_hasta=`));
  await expect(page.getByRole("checkbox", { name: `Seleccionar ${EN_10_DIAS}` })).toBeVisible();

  // ── El tablero: las cuatro, y luego cada filtro ──────────────────────────
  await page.goto("/oportunidades");
  for (const titulo of [VENCIDO, EN_10_DIAS, EN_20_DIAS, EN_41_DIAS]) {
    await expect(tarjeta(page, titulo)).toBeVisible({ timeout: 20_000 });
  }
  const plazo = page.getByRole("combobox", { name: "Filtrar por plazo de presentación" });
  const porEtiqueta = page.getByRole("combobox", { name: "Filtrar por etiqueta en Oportunidades" });
  const responsable = page.getByRole("combobox", { name: "Filtrar por responsable" });
  const filtros = page.getByRole("button", { name: /^Filtros/ });
  await filtros.click();

  // Cada paso: la consulta lleva exactamente esos filtros (`null`: no viaja),
  // el servidor responde con el total del conjunto filtrado y el tablero
  // enseña eso. Con cuatro oportunidades un filtro en el navegador también
  // dejaría las tarjetas correctas; la consulta es lo que lo distingue.
  const tablero = (filtros: Record<string, string | null>, accion: () => Promise<void>) =>
    alServidor(page, "/api/v1/pursuits", filtros, accion);

  expect(await tablero({ plazo: "vencido" }, () => elegir(page, plazo, "Plazo vencido"))).toBe(1);
  await seVenSolo(page, [VENCIDO]);
  await expect(page.getByText("1 oportunidad casa con los filtros", { exact: false })).toBeVisible();
  await expect(page.getByText("El plazo solo cuenta las abiertas sin presentar.", { exact: false })).toBeVisible();

  expect(await tablero({ plazo: "30d" }, () => elegir(page, plazo, "Vence en 30 días"))).toBe(2);
  await seVenSolo(page, [EN_10_DIAS, EN_20_DIAS]);
  await expect(page.getByText("2 oportunidades casan con los filtros", { exact: false })).toBeVisible();

  // Plazo y etiqueta a la vez: la prioritaria que vence en 41 días no entra.
  expect(
    await tablero({ plazo: "30d", etiqueta: String(prioritaria) }, () => elegir(page, porEtiqueta, "Prioritaria")),
  ).toBe(1);
  await seVenSolo(page, [EN_10_DIAS]);

  expect(
    await tablero({ plazo: null, etiqueta: String(prioritaria) }, () => elegir(page, plazo, "Cualquier plazo")),
  ).toBe(2);
  await seVenSolo(page, [EN_10_DIAS, EN_41_DIAS]);

  await elegir(page, porEtiqueta, "Todas las etiquetas");
  expect(
    await tablero({ etiqueta: null, responsible_user_id: String(companera.userId) }, () =>
      elegir(page, responsable, companera.nombre),
    ),
  ).toBe(1);
  await seVenSolo(page, [EN_20_DIAS]);

  await elegir(page, responsable, "Todos los responsables");
  expect(
    await tablero({ responsible_user_id: null, q: "videoconferencia" }, () =>
      page.getByRole("textbox", { name: "Buscar oportunidad" }).fill("videoconferencia"),
    ),
  ).toBe(1);
  await seVenSolo(page, [EN_41_DIAS]);

  // Un filtro sin nada que casar lo dice y ofrece quitarlos.
  expect(await tablero({ q: "videoconferencia", plazo: "vencido" }, () => elegir(page, plazo, "Plazo vencido"))).toBe(
    0,
  );
  await expect(page.getByText("Ninguna oportunidad con estos filtros")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Quitar filtros" }).click();
  await seVenSolo(page, [VENCIDO, EN_10_DIAS, EN_20_DIAS, EN_41_DIAS]);
  await page.keyboard.press("Escape");
  await expect(plazo).toHaveCount(0);

  // ── En móvil: los mismos filtros, tras su botón, y una fase abierta cada vez
  await page.setViewportSize({ width: 390, height: 844 });
  await filtros.click();
  expect(await tablero({ plazo: "14d" }, () => elegir(page, plazo, "Vence en 14 días"))).toBe(1);
  await page.keyboard.press("Escape");
  await seVenSolo(page, [EN_10_DIAS]);

  const fase = (nombre: string) => page.getByRole("region", { name: nombre, exact: true }).getByRole("button").first();
  await expect(fase("Identificada")).toHaveAttribute("aria-expanded", "true");
  await fase("En cualificación").click();
  await expect(tarjeta(page, EN_10_DIAS)).toHaveCount(0);
  await fase("Identificada").click();
  await expect(tarjeta(page, EN_10_DIAS)).toBeVisible();
});

/**
 * Lanza *accion*, espera el GET a *ruta* cuyos parámetros casan con *filtros*
 * (`null`: el parámetro no viaja) y devuelve el `total` que respondió.
 */
async function alServidor(
  page: Page,
  ruta: string,
  filtros: Record<string, string | null>,
  accion: () => Promise<void>,
): Promise<number> {
  const [respuesta] = await Promise.all([
    page.waitForResponse((candidata) => {
      const url = new URL(candidata.url());
      return (
        candidata.request().method() === "GET" &&
        url.pathname === ruta &&
        Object.entries(filtros).every(([nombre, valor]) => url.searchParams.get(nombre) === valor)
      );
    }),
    accion(),
  ]);
  expect(respuesta.status(), `GET ${ruta}`).toBe(200);
  return ((await respuesta.json()) as { total: number }).total;
}

/** Abre el desplegable de Radix y elige la opción por su rótulo. */
async function elegir(page: Page, desplegable: Locator, opcion: string): Promise<void> {
  await desplegable.click();
  await page.getByRole("option", { name: opcion, exact: true }).click();
  await expect(desplegable).toHaveText(opcion);
}

/** La tarjeta de una oportunidad en el tablero, en la columna que sea: su enlace dice el órgano y el título. */
function tarjeta(page: Page, titulo: string): Locator {
  return page.getByRole("main").getByRole("link", { name: titulo });
}

/** El tablero enseña exactamente *titulos*. */
async function seVenSolo(page: Page, titulos: string[]): Promise<void> {
  for (const titulo of titulos) await expect(tarjeta(page, titulo)).toBeVisible();
  for (const titulo of [VENCIDO, EN_10_DIAS, EN_20_DIAS, EN_41_DIAS].filter((t) => !titulos.includes(t))) {
    await expect(tarjeta(page, titulo)).toHaveCount(0);
  }
}
