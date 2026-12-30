import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { expect, test } from "@playwright/test";

/**
 * Regenera las capturas del producto que enseña la landing.
 *
 * Existe porque no existía. Los `.webp` de `app/(publico)/_assets/` se tomaron
 * a mano en agosto de 2026 y desde entonces el producto siguió cambiando sin
 * que nada lo notara. Lo que quedó publicado en la portada durante semanas es
 * un buen resumen del problema: un aviso amarillo de «Score degradado», dos
 * chips con identificadores en crudo del backend (`sin_historico_competencia`,
 * `sin_senal_tecnica`), un panel que decía «ADR-014 · backend» —la referencia
 * interna de una decisión de arquitectura— y un órgano sin adjudicaciones
 * registradas. Todo cierto, todo interno, y todo enseñado como el mejor
 * escaparate del producto.
 *
 * No es un test del producto: lo único que afirma es que la escena está
 * completa. Es una herramienta que vive en `e2e/` porque así hereda gratis lo
 * que necesita —el servidor de `playwright.config.ts` y la sesión de
 * `auth.setup.ts`— en vez de reimplementar login y arranque en un script
 * suelto. Por eso se salta salvo que se pidan explícitamente las capturas.
 *
 * ## Cómo se regeneran
 *
 * Con una base propia, no la de los E2E: la escena añade expedientes que ellos
 * cuentan. La API se arranca **después** de sembrar, porque guarda en memoria
 * las señales del score. Desde la raíz del repo, con la base `tenderflow_capturas`
 * creada (y sus extensiones `vector`, `pg_trgm` y `unaccent`):
 *
 *     export ENV=dev DATABASE_URL=postgresql://…@localhost:5432/tenderflow_capturas
 *     alembic upgrade head
 *     python scripts/seed_dev.py --with-predicciones
 *     python scripts/seed_capturas.py
 *     APP_PROFILE=api python -m uvicorn api.app:app --port 8080
 *
 * y en otra terminal, dentro de `web/`:
 *
 *     API_BASE_URL=http://localhost:8080 npm run build && npm run start
 *     npm run capturas:landing
 *
 * Con `next dev` la captura saca la insignia de desarrollo de Next: por eso el
 * build.
 *
 * ## Qué se captura, y por qué así
 *
 * El expediente es el primero de la escena de `scripts/seed_capturas.py`: un
 * «Caliente» con histórico, evidencia técnica y un perfil contra el que medir
 * la afinidad, así que el desglose sale con sus seis dimensiones. La portada
 * llegó a enseñar durante semanas una bandeja llena de avisos porque nadie los
 * comprobaba: ahora, si vuelve alguno, no se guarda ninguna imagen.
 *
 * El tema se fuerza con `emulateMedia` y no tocando `localStorage`: los dos
 * providers de la app son `next-themes` con `defaultTheme="system"`, así que
 * emular la preferencia del sistema es exactamente lo que hará el navegador de
 * un visitante.
 *
 * Se capturan los dos recortes en **los dos temas**: `radar-hero.webp` y
 * `radar-hero-movil.webp` (oscuro) y sus variantes `-claro`
 * (`radar-hero-claro.webp`, `radar-hero-movil-claro.webp`).
 * `CapturaProducto` las sirve con `<source media="(prefers-color-scheme: dark)">`
 * para que quien tiene el sistema en claro no vea una consola oscura. Importa
 * los cuatro ficheros: borrar uno rompe el build.
 *
 * El recorte estrecho no es la misma imagen reducida: una consola de escritorio
 * a 375 px deja el texto de la tabla por debajo de 2 px. Se captura el cuerpo
 * del inspector del Radar (score, banda y desglose), que es estrecho por
 * naturaleza y cuenta la misma historia. Hasta el 2026-11-16 se tomaba de
 * `/detalle` a 375 px esperando «Desglose de score», que ya no vive allí.
 */

/** El primero de `_DESTACADAS` en `scripts/seed_capturas.py`. */
const EXPEDIENTE = "Mantenimiento y evolución de SAP S/4HANA para la gestión económica";

/** Lo que la portada no puede enseñar: que al score le falta algo. */
const AVISOS =
  /Score incompleto|Sin histórico|Sin señal técnica|Sin predicción|importe frente a todo el histórico|No nos consta a qué se dedica/i;

const DESTINO = path.resolve(__dirname, "..", "src", "app", "(publico)", "_assets");

/** Mismo ancho que `responsive.spec.ts`, para no inventar otro. */
const ESCRITORIO = { width: 1440, height: 900 };

/** Calidad alta pero con pérdida: son capturas de interfaz, no fotografía, y
 *  el peso viaja en el LCP de la portada. Los ficheros anteriores rondaban los
 *  150 KB y 41 KB; conviene no alejarse de ahí. */
const WEBP = { quality: 82 } as const;

/**
 * `sharp` se importa aquí dentro y no en la cabecera del módulo.
 *
 * No está declarado en `web/package.json`: llega como dependencia **opcional y
 * transitiva** de `next`. Un `import` de nivel superior lo convertiría en
 * requisito de cargar el fichero, y Playwright carga todos los specs para
 * listarlos — así que un `npm ci --omit=optional`, o una versión de Next que
 * deje de traerlo, rompería el listado de tests y el typecheck por un paquete
 * que nadie declaró. Dentro de la función, el coste lo paga sólo quien ejecuta
 * la herramienta, y el mensaje dice qué hacer.
 */
async function guardarWebp(png: Buffer, nombre: string): Promise<void> {
  let sharp;
  try {
    ({ default: sharp } = await import("sharp"));
  } catch {
    throw new Error(
      "Falta `sharp`, que convierte las capturas a webp. Llega como dependencia " +
        "opcional de next: instálalo con `npm i -D sharp` si tu instalación lo omitió.",
    );
  }
  await mkdir(DESTINO, { recursive: true });
  const webp = await sharp(png).webp(WEBP).toBuffer();
  await writeFile(path.join(DESTINO, nombre), webp);
}

/**
 * Radar con el expediente de la escena seleccionado y su inspector abierto.
 *
 * Se selecciona como en `responsive.spec.ts`: por la celda de selección de su
 * fila (`[data-active]` solo lo emite `radar-fila.tsx`), no con un clic en el
 * título, que no abre el inspector. Antes se cierra la franja de primer uso
 * del ámbito, que no forma parte de lo que la portada enseña.
 */
async function abrirInspector(page: import("@playwright/test").Page): Promise<void> {
  await page.goto("/radar");
  await page.getByRole("button", { name: "Entendido, no volver a mostrar" }).click();
  const fila = page.locator("[data-active]").filter({ hasText: EXPEDIENTE }).first();
  await expect(fila, "Falta la escena: python scripts/seed_capturas.py").toBeVisible({ timeout: 20_000 });
  await fila.locator('[data-slot="radar-fila-seleccion"]').click();

  // La columna entera: la banda está en la cabecera, fuera de la región con scroll.
  const inspector = page.getByRole("region", { name: "Detalle de la señal" }).locator("..");
  await expect(inspector).toContainText("Caliente");
  await expect(inspector.getByText("Afinidad", { exact: true })).toBeVisible();
  await expect(page.getByText(AVISOS)).toHaveCount(0);
}

test.describe("Capturas de la landing", () => {
  test.skip(!process.env.CAPTURAS, "Herramienta, no test: se ejecuta con CAPTURAS=1");
  test.skip(({ browserName }) => browserName !== "chromium", "Una sola familia de capturas");
  // La imagen ocupa hasta 1104 px CSS en la portada: a 1x se vería borrosa en
  // una pantalla de densidad 2. `next/image` sirve después el ancho que toque.
  test.use({ deviceScaleFactor: 2 });

  for (const tema of ["dark", "light"] as const) {
    const sufijo = tema === "light" ? "-claro" : "";

    test(`bandeja del Radar (${tema})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: tema });
      await page.setViewportSize(ESCRITORIO);
      await abrirInspector(page);

      const png = await page.screenshot({ animations: "disabled" });
      await guardarWebp(png, `radar-hero${sufijo}.webp`);
    });

    test(`recorte estrecho del inspector (${tema})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: tema });
      await page.setViewportSize(ESCRITORIO);
      await abrirInspector(page);

      // El inspector desde su cabecera (score, banda y título) hasta el final
      // del desglose. Mide 432 px de ancho, así que no hace falta reducir una
      // pantalla de escritorio. La cabecera queda fuera de la región con
      // scroll, por eso se recorta sobre la columna y no sobre la región.
      const columna = await page.getByRole("region", { name: "Detalle de la señal" }).locator("..").boundingBox();
      const finDesglose = await page.getByRole("heading", { name: "Siguiente paso" }).boundingBox();
      if (!columna || !finDesglose) throw new Error("No se encontró el inspector del Radar");
      const png = await page.screenshot({
        animations: "disabled",
        // 24: el relleno de la caja de «Siguiente paso», que tiene fondo propio.
        clip: { ...columna, height: finDesglose.y - columna.y - 24 },
      });
      await guardarWebp(png, `radar-hero-movil${sufijo}.webp`);
    });
  }
});
