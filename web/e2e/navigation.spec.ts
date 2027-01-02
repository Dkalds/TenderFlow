import { test, expect } from "./base";
import { ALL_PAGES } from "../src/lib/navigation";
import { legacyRedirects, redirectsDeEspaciosAbsorbidos, VISTAS_MUDADAS } from "../src/lib/space-views";
import { SEED_LICITACION } from "./fixtures";

/**
 * Navegación con sesión real contra el backend sembrado.
 *
 * Antes estos tests aceptaban "estoy en el dashboard O en el login" como
 * éxito: sin sesión todas las rutas redirigían a /login, así que el bucle de
 * 26 páginas cargaba 26 veces la misma pantalla de login y pasaba igual con la
 * aplicación entera rota. Y el filtro de errores de consola descartaba
 * "fetch", "500" y "404" porque no había backend — justo las señales que
 * importan. Ahora hay sesión, hay datos, y cada aserción exige una sola
 * respuesta correcta.
 */

const REDIRECTS = legacyRedirects();
const SLUGS_REDIRIGIDOS = new Set(REDIRECTS.map((r) => r.source.replace(/^\//, "")));
const PAGINAS_DE_CONTENIDO = ALL_PAGES.filter((p) => !SLUGS_REDIRIGIDOS.has(p.slug));

/**
 * Ruido que no delata un fallo de la aplicación: violaciones de la CSP en modo
 * Report-Only y los scripts de Vercel Analytics, que solo existen desplegados
 * en Vercel y dan 404 en cualquier otro entorno.
 */
function esRuidoConocido(texto: string): boolean {
  return /Content[- ]Security[- ]Policy|Report Only|favicon|_vercel\/(speed-)?insights/i.test(texto);
}

test.describe("Sin sesión", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("una ruta protegida redirige a /login", async ({ page }) => {
    await page.goto("/resumen");
    await expect(page).toHaveURL(/\/login/);
  });
});

test.describe("Con sesión", () => {
  test("el Resumen enseña las licitaciones sembradas, y una se elige en el mapa", async ({ page }) => {
    await page.goto("/resumen");

    await expect(page).toHaveURL(/\/resumen/);
    await expect(page.locator("nav").first()).toBeVisible();
    // La cifra del titular sale de contar en backend: si la API no responde o
    // devuelve vacío, aquí no hay un 12 y el test cae. Es la aserción que
    // distingue "la página pinta" de "la página pinta datos".
    await expect(page.getByRole("heading", { level: 1 })).toContainText("12 en plazo", { timeout: 20000 });

    // Las marcas solo se colocan con medidas reales, que en jsdom no hay. Con el
    // teclado: el centro de una marca puede caer entre el punto y su nombre.
    const carta = page.getByRole("group", { name: "Carta de cierres" });
    await carta.getByRole("button", { name: new RegExp(SEED_LICITACION.titulo) }).press("Enter");
    const ficha = page.getByRole("region", { name: "Licitación elegida" });
    await expect(ficha.getByRole("heading", { name: SEED_LICITACION.titulo })).toBeVisible();
  });

  test("la barra de ámbito cuenta las licitaciones sembradas", async ({ page }) => {
    // En Competencia: Licitaciones no lleva barra y, desde `md`, el Resumen no pinta
    // el recuento.
    await page.goto("/competencia");
    // `visible`: el recuento va también en la fila de la barra de móvil, que a
    // este ancho está oculta.
    const barra = page.locator('[data-slot="barra-ambito"]');
    await expect(barra.getByText(/15 licitaciones/).filter({ visible: true })).toBeVisible({ timeout: 20000 });
  });

  // Derivado de las mismas tablas que consume next.config.ts: si alguien añade
  // o quita un redirect, queda cubierto solo. Se mira la cabecera, sin cargar
  // la pantalla de destino: el contrato es el 308 y su `?vista=`.
  test("las rutas heredadas redirigen a su vista, de forma permanente", async ({ request }) => {
    const conCondicion = [...redirectsDeEspaciosAbsorbidos(), ...VISTAS_MUDADAS].map(
      ({ source, has = [], destination }) => ({
        source: `${source}?${has.map(({ key, value }) => `${key}=${value}`).join("&")}`,
        destination,
      }),
    );
    for (const { source, destination } of [...REDIRECTS, ...conCondicion]) {
      const respuesta = await request.get(source, { maxRedirects: 0 });
      expect.soft(respuesta.status(), source).toBe(308);
      expect.soft(respuesta.headers()["location"], source).toBe(destination);
    }
  });

  // El marco responde antes de que hidrate la pantalla. Lo que falla aquí es la
  // vigilancia de `base.ts`: un error de hidratación no se nota en lo que se ve.
  // Varias pantallas de partida porque la carrera no sale en todas las cargas.
  for (const partida of ["/resumen", "/mi-pipeline", "/equipo", "/mercado"]) {
    test(`se puede ir de ${partida} a Radar mientras aún carga`, async ({ page }) => {
      // Pulsado antes de que hidrate el marco, el enlace recarga la página y no hay
      // carrera que probar: se vuelve a empezar.
      await expect(async () => {
        await page.goto(partida, { waitUntil: "commit" });
        await page.getByRole("navigation", { name: "Espacios" }).getByRole("link", { name: "Radar" }).click();
        await expect(page).toHaveURL(/\/radar/);
        const documento = await page.evaluate(() => performance.getEntriesByType("navigation")[0].name);
        expect(new URL(documento).pathname, "navegó recargando la página").toBe(partida);
      }).toPass({ timeout: 20_000 });
      await expect(page.getByRole("button", { name: `Seleccionar ${SEED_LICITACION.tituloRadar}` })).toBeVisible();
    });
  }

  // CU-43: los avisos y correos ya enviados apuntan a Mercado.
  test("el enlace de un aviso antiguo abre Renovaciones en la Agenda, con su filtro", async ({ page }) => {
    await page.goto("/mercado?vista=renovaciones&tecnologia=SAP");

    await expect(page).toHaveURL(/\/mi-pipeline\?/);
    await expect(page.getByRole("tab", { name: "Renovaciones" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("combobox", { name: "Horizonte de vencimiento" })).toBeVisible({ timeout: 20_000 });
    await expect(page.locator('[data-slot="barra-ambito"]')).toContainText("SAP");
  });

  for (const pagina of PAGINAS_DE_CONTENIDO) {
    test(`/${pagina.slug} carga sin errores de consola`, async ({ page }) => {
      const errores: string[] = [];
      page.on("console", (msg) => {
        // "Failed to load resource: … 404" no incluye la URL en el texto, así
        // que ese caso se filtra por respuesta (abajo) y no por mensaje.
        const esFalloDeRecurso = /Failed to load resource/i.test(msg.text());
        if (msg.type() === "error" && !esRuidoConocido(msg.text()) && !esFalloDeRecurso) {
          errores.push(msg.text());
        }
      });
      page.on("pageerror", (err) => errores.push(err.message));
      page.on("response", (respuesta) => {
        if (respuesta.status() >= 400 && !esRuidoConocido(respuesta.url())) {
          errores.push(`${respuesta.status()} ${respuesta.url()}`);
        }
      });

      await page.goto(`/${pagina.slug}`);

      // La URL se mantiene: no hubo redirect a login ni a un 404.
      await expect(page).toHaveURL(new RegExp(`/${pagina.slug}`));
      // Se exige contenido en `main`, no un heading concreto: el nivel varía
      // por página (h1 en Resumen, h3 en Radar) y anclar el test a eso lo
      // haría fallar por rediseños que no rompen nada.
      const principal = page.locator("main").first();
      await expect(principal).toBeVisible({ timeout: 20000 });
      await expect(principal).not.toBeEmpty();
      // `main` ya lo pinta el HTML del servidor: sin esta espera, el fallo de
      // una consulta que sale tras hidratar llegaba después de la aserción.
      await page.waitForLoadState("networkidle");
      expect(errores, `Errores de consola en /${pagina.slug}`).toEqual([]);
    });
  }
});
