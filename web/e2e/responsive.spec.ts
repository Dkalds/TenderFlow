import { test, expect, type Page } from "./base";
import { SEED_LICITACION } from "./fixtures";

/**
 * Navegación móvil real (cierra el [P1] de docs/IMPROVEMENT_BACKLOG.md).
 *
 * Los dos tests anteriores solo afirmaban `expect(body).toBeVisible()`. El
 * primero llegaba a construir un localizador del hamburguesa con tres
 * estrategias encadenadas y **nunca lo usaba** — el prefijo `_` existía para
 * callar al linter. Es decir: la única cobertura declarada de la experiencia
 * móvil pasaba con la navegación completamente rota, y por debajo de `md` la
 * sidebar es `hidden md:flex`, así que el drawer es la única forma de cambiar
 * de sección.
 *
 * Estos tests fallan si se elimina la navegación móvil: sin `.or()`, sin `if`,
 * sin `.catch()`. Desde 2026-11 el drawer es una barra inferior con los cuatro
 * espacios del triaje y una hoja «Más» con el resto.
 *
 * La navegación era, además, lo único que se cubría: el **contenido** seguía
 * siendo de escritorio. El Radar era una tabla de escritorio con 666 px de
 * ancho mínimo, así que a 375 px la acción quedaba a dos pantallazos de scroll
 * horizontal del título. Los tests de abajo miden eso donde se puede medir —un
 * navegador con layout real— porque en jsdom no hay ni anchos ni media queries.
 */

const MOVIL = { width: 375, height: 812 };
const ESCRITORIO = { width: 1440, height: 900 };

async function expectDocumentFits(page: import("@playwright/test").Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

/**
 * En el dashboard el documento no scrollea nunca en alto: el marco mide el
 * viewport y cada pantalla desplaza su propia caja.
 *
 * Lo rompe un `absolute` sin ancestro posicionado dentro de esa caja —un
 * `sr-only`, los `<select>` nativos que Radix pinta en los formularios—: su
 * bloque contenedor pasa a ser el viewport, la caja no lo recorta y alarga el
 * documento. La rueda sobre la cabecera o el rail bajaba entonces la página
 * entera hacia una franja en blanco (la ficha de oportunidad llegó a medir
 * 1356 px a 1366×768). De ahí el `relative` de cada caja con scroll; ver
 * `space-shell.tsx`.
 *
 * Va aparte de `expectDocumentFits` porque las páginas públicas son largas a
 * propósito. La ficha de oportunidad, donde más se notaba, no se mide aquí:
 * la semilla E2E no crea ninguna.
 */
async function expectDocumentFitsVertically(page: import("@playwright/test").Page) {
  const sobrante = await page.evaluate(
    () => document.documentElement.scrollHeight - document.documentElement.clientHeight,
  );
  expect(sobrante).toBeLessThanOrEqual(1);
}

/**
 * La pantalla llena el alto que le deja el cromo, y nada más.
 *
 * `#main-content` se queda con lo que dejan la barra de ámbito y, en las
 * pantallas con ámbito, la franja de primer uso (`ambito-intro.tsx`), que el
 * E2E no cierra. Una pantalla más alta ya no alarga el documento: desplaza
 * `#main-content`, así que se miden los dos. Y tiene que llegar abajo del todo:
 * con un alto propio más corto dejaría un hueco en blanco bajo ella.
 *
 * El alto de `main` se toma de `clientHeight` y no de su caja: una barra
 * horizontal suya (las acciones del inspector del Radar desde `xl`) es otro
 * desborde, y no de esta medida.
 */
async function expectPantallaLlenaElAlto(page: import("@playwright/test").Page) {
  await expectDocumentFitsVertically(page);
  const medida = await page.locator("#main-content").evaluate((main) => ({
    sobrante: main.scrollHeight - main.clientHeight,
    hueco: main.clientHeight - (main.lastElementChild as HTMLElement).offsetHeight,
    finVentana: window.innerHeight - main.getBoundingClientRect().bottom,
  }));
  expect(medida.sobrante).toBeLessThanOrEqual(1);
  expect(Math.abs(medida.hueco)).toBeLessThanOrEqual(1);
  expect(Math.abs(medida.finVentana)).toBeLessThanOrEqual(1);
}

/** La parte de la barra de ámbito que se desplaza: Buscar, Exportar y la campana van fuera. */
const cajaDelAmbito = (page: import("@playwright/test").Page) => page.locator('[data-slot="ambito-desplazable"]');

/**
 * Con la barra de ámbito llena, lo que se desplaza es la caja del ámbito: el
 * contenedor de chips no encoge por debajo de su contenido. Con `min-w-0` era el
 * único hijo que cedía ancho (sus hermanos son `flex-none`), y los chips y
 * «+ Añadir» se le salían por encima de lo que venía detrás.
 */
async function expectChipsDelAmbitoSinSolape(page: import("@playwright/test").Page) {
  const barra = page.locator('[data-slot="barra-ambito"]');
  const chips = barra.locator('[data-slot="ambito-chips"]');
  await expect(chips.getByRole("button", { name: "+ Añadir" })).toBeVisible();

  const { recorte, solape } = await chips.evaluate((el) => {
    const anadir = [...el.querySelectorAll("button")].at(-1)!.getBoundingClientRect();
    const siguiente = el.nextElementSibling!.getBoundingClientRect();
    return { recorte: el.scrollWidth - el.clientWidth, solape: anadir.right - siguiente.left };
  });
  expect(recorte).toBeLessThanOrEqual(1);
  expect(solape).toBeLessThanOrEqual(0.5);

  // Y se desplaza de verdad: si cupiera, no habría nada que encoger y lo de
  // arriba pasaría en vacío.
  const desplazamiento = await cajaDelAmbito(page).evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(desplazamiento).toBeGreaterThan(0);
  await expectUtilidadesALaVista(page);
}

/** Buscar, Exportar y la campana, enteros dentro de la barra: con la ficha anclada la campana quedaba fuera. */
async function expectUtilidadesALaVista(page: import("@playwright/test").Page) {
  const barra = page.locator('[data-slot="barra-ambito"]');
  // Reintenta: «Exportar» y la campana llegan diferidos y cambian de nodo tras pintar.
  await expect(async () => {
    const caja = (await barra.boundingBox())!;
    for (const nombre of [/^Buscar/, "Exportar ámbito", /^Notificaciones/]) {
      const boton = await barra.getByRole("button", { name: nombre }).boundingBox({ timeout: 1_000 });
      expect(boton, String(nombre)).not.toBeNull();
      expect(boton!.x, String(nombre)).toBeGreaterThanOrEqual(caja.x);
      expect(boton!.x + boton!.width, String(nombre)).toBeLessThanOrEqual(caja.x + caja.width);
    }
  }).toPass({ timeout: 10_000 });
}

/**
 * La superficie pública, a los tres anchos.
 *
 * No estaba cubierta: los tests de abajo miden el dashboard, que es donde vive
 * el problema histórico de las tablas anchas. Pero la portada es la única
 * página que ve alguien que no ha entrado nunca, y un scroll horizontal ahí se
 * paga en la primera pantalla. Sin sesión, porque con cookie `/` redirige.
 */
test.describe("Superficie pública sin sesión", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  for (const viewport of [MOVIL, { width: 768, height: 1024 }, ESCRITORIO]) {
    test(`la portada cabe a ${viewport.width}px`, async ({ page }) => {
      await page.setViewportSize(viewport);
      await page.goto("/");
      await expect(page.locator("h1")).toBeVisible();
      await expectDocumentFits(page);
    });
  }

  test("en móvil el header ofrece navegación, no solo el logo", async ({ page }) => {
    // La nav de secciones era `hidden … sm:flex` sin alternativa: por debajo de
    // 640px, las dos páginas que reparten autoridad interna hacia los hubs
    // desaparecían del chrome y solo quedaban los dos botones de acceso.
    await page.setViewportSize(MOVIL);
    await page.goto("/");

    await expect(page.locator('header a[href="/licitaciones"]')).toBeVisible();
    await expect(page.locator('header a[href="/cpv"]')).toBeVisible();
  });
});

test.describe("Móvil (375×812)", () => {
  test.use({ viewport: MOVIL });

  test("la barra inferior es la vía de navegación y «Más» abre el resto", async ({ page }) => {
    await page.goto("/resumen");

    // El rail de espacios (la navegación de escritorio) es `md:flex`: por
    // debajo de ese ancho no existe, y la barra inferior es la alternativa.
    await expect(page.getByRole("navigation", { name: "Espacios" })).toBeHidden();

    const barra = page.getByRole("navigation", { name: "Navegación principal" });
    await expect(barra).toBeVisible();
    // Un destino concreto, no "algún enlace": si la barra deja de navegar, el
    // test tiene que caer.
    await barra.getByRole("link", { name: "Radar" }).click();
    await expect(page).toHaveURL(/\/radar/);
    await expect(barra.getByRole("link", { name: "Radar" })).toHaveAttribute("aria-current", "page");

    await barra.getByRole("button", { name: "Más" }).click();
    const hoja = page.getByRole("dialog");
    await expect(hoja.getByRole("navigation", { name: /navegación móvil/i })).toBeVisible();
    await hoja.getByRole("link", { name: "Mercado" }).click();
    await expect(page).toHaveURL(/\/mercado/);
    await expect(hoja).toBeHidden();
  });

  test("la campana y Buscar están a la vista, no al final de la barra de ámbito", async ({ page }) => {
    // Antes vivían al final de una barra que se desplaza en horizontal: a 375
    // px quedaban a ~450 px de scroll, fuera de la pantalla.
    await page.goto("/radar");
    const superior = page.locator('[data-slot="barra-superior-movil"]');
    for (const nombre of [/^Notificaciones/, /^Buscar$/]) {
      const boton = superior.getByRole("button", { name: nombre });
      // `boundingBox()` no espera: mientras la página se revela, el botón está y no mide.
      await expect(boton).toBeVisible();
      const caja = await boton.boundingBox();
      expect(caja).not.toBeNull();
      expect(caja!.x + caja!.width).toBeLessThanOrEqual(MOVIL.width);
    }
  });

  test("las barras van encima y debajo del contenido y la pantalla cabe en alto", async ({ page }) => {
    // El marco era una fila también en móvil: la barra quedaba como una
    // columna de ~181px a la izquierda y el contenido se estrujaba en ~194px.
    // Las medidas de desborde no lo veían porque nada desbordaba: miden el
    // ancho del documento, no el del contenido.
    await page.goto("/radar");
    await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible({
      timeout: 20_000,
    });

    const superior = await page.locator('[data-slot="barra-superior-movil"]').boundingBox();
    const inferior = await page.getByRole("navigation", { name: "Navegación principal" }).boundingBox();
    const contenido = await page.locator("#main-content").boundingBox();
    expect(superior).not.toBeNull();
    expect(inferior).not.toBeNull();
    expect(contenido).not.toBeNull();

    expect(contenido!.x).toBeLessThanOrEqual(1);
    expect(contenido!.width).toBeGreaterThanOrEqual(MOVIL.width - 1);
    expect(contenido!.y).toBeGreaterThanOrEqual(superior!.y + superior!.height);
    // `#main-content` se queda con lo que dejan las barras: la inferior va en el
    // flujo del marco, no flota encima del final de la pantalla.
    expect(contenido!.y + contenido!.height).toBeLessThanOrEqual(inferior!.y + 1);
    expect(inferior!.y + inferior!.height).toBeLessThanOrEqual(MOVIL.height + 1);
    // Que `#main-content` quepa no basta: un absoluto de la lista que cuelgue
    // del viewport alarga el documento sin mover ninguna caja.
    await expectDocumentFitsVertically(page);
  });

  test("lo que está en plazo se lee en tarjetas y se filtra desde una hoja, sin desbordar", async ({ page }) => {
    await page.goto("/detalle");
    // `exact`: la estrella de la tarjeta también lleva el título («Seguir …»).
    await expect(page.getByRole("button", { name: SEED_LICITACION.titulo, exact: true })).toBeVisible({
      timeout: 20_000,
    });
    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
    // La lista se desplaza dentro de su sección, y esa sección solo hacia abajo: el documento no lo nota.
    const deLado = await page
      .getByRole("region", { name: "Licitaciones abiertas" })
      .evaluate((lista) => lista.scrollWidth - lista.clientWidth);
    expect(deLado).toBe(0);

    const hoja = page.getByRole("dialog");
    await expect(async () => {
      await page.getByRole("button", { name: "Filtros" }).first().click();
      await expect(hoja).toBeVisible({ timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
    await expectDocumentFits(page);
    await hoja.getByRole("button", { name: /^Ver / }).click();
    await expect(hoja).toHaveCount(0);

    // Al bajar, la barra se queda arriba y las casillas de las tarjetas pasan por debajo, no por encima.
    const tapada = await page.getByRole("button", { name: "Filtros" }).evaluate(async (boton) => {
      let lista = boton.parentElement!;
      while (!/auto|scroll/.test(getComputedStyle(lista).overflowY)) lista = lista.parentElement!;
      const tapan: string[] = [];
      for (lista.scrollTop = 200; ; lista.scrollTop += 16) {
        await new Promise(requestAnimationFrame);
        const { x, y, width, height } = boton.getBoundingClientRect();
        // La casilla cae a la izquierda del botón.
        for (const punto of [20, width / 2]) {
          const encima = document.elementFromPoint(x + punto, y + height / 2);
          if (!boton.contains(encima)) tapan.push(encima?.getAttribute("aria-label") ?? String(encima?.tagName));
        }
        if (lista.scrollTop >= Math.min(600, lista.scrollHeight - lista.clientHeight - 1)) return tapan;
      }
    });
    expect(tapada).toEqual([]);
  });

  test("de las abiertas a las cerradas se pasa con el dedo, y también caben a lo ancho", async ({ page }) => {
    await page.goto("/detalle");
    const cerradas = page.getByRole("region", { name: "Licitaciones cerradas" });
    await expect(async () => {
      await page.getByRole("button", { name: "Cerradas", exact: true }).click();
      await expect(cerradas).toBeVisible({ timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
    await expect(page.getByRole("heading", { level: 1, name: /^\d+ licitaciones cerradas/ })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /^Seleccionar / }).first()).toBeVisible();
    expect(await cerradas.evaluate((lista) => lista.scrollWidth - lista.clientWidth)).toBe(0);
    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
  });

  test("el Radar cabe a lo ancho: ni la lista ni la página desbordan", async ({ page }) => {
    await page.goto("/radar");
    // Sin una fila real no hay nada que pueda desbordar y la medida daría verde
    // con la tabla intacta: se espera a un expediente concreto del seed.
    await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible({
      timeout: 20000,
    });

    // La lista tiene `overflow-y-auto`, y por CSS eso vuelve `auto` también el
    // eje X: una tabla de siete columnas se le desborda dentro sin que el body
    // se entere. Es la medida que de verdad delata el escritorio plegado, así
    // que va primera.
    const desbordeLista = await page
      .locator('[data-slot="radar-lista"]')
      .evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(desbordeLista).toBeLessThanOrEqual(1);

    // El contenedor con scroll de la aplicación (`<main id="main-content">`) y,
    // por último, el documento: aquí caía la cabecera de columnas, que vivía
    // fuera de la lista.
    const desbordeMain = await page.locator("#main-content").evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(desbordeMain).toBeLessThanOrEqual(1);

    const desbordeDocumento = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(desbordeDocumento).toBeLessThanOrEqual(1);
  });

  test("descartar y abrir una señal se pulsan sin seleccionarla ni buscarlas", async ({ page }) => {
    await page.goto("/radar");
    await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible({
      timeout: 20000,
    });

    // En escritorio estas acciones aparecen al seleccionar la fila. En táctil no
    // hay hover, así que tienen que estar visibles de entrada: se mira la
    // primera fila **sin haberla tocado**.
    const acciones = page.locator('[data-slot="radar-acciones"]').first();
    await expect(acciones).toBeVisible();

    const abrir = acciones.getByRole("button", { name: "Abrir" });
    const descartar = acciones.getByRole("button", { name: /^Descartar / });

    // WCAG 2.5.8 pide 24×24 px reales; la ficha móvil va a 36 y se comprueba
    // que no se quede por debajo del mínimo si alguien la reajusta.
    for (const boton of [abrir, descartar]) {
      await expect(boton).toBeVisible();
      await expect(boton).toBeInViewport();
      const caja = await boton.boundingBox();
      expect(caja).not.toBeNull();
      expect(caja!.width).toBeGreaterThanOrEqual(24);
      expect(caja!.height).toBeGreaterThanOrEqual(24);
    }
  });

  test("la ficha de una licitación se consulta sin desbordar la página", async ({ page }) => {
    await page.goto(`/detalle?lic=${SEED_LICITACION.id}`);
    await expect(page.getByText(SEED_LICITACION.titulo).first()).toBeVisible({ timeout: 20_000 });

    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
  });

  for (const [pantalla, ruta, listo] of [
    ["Órganos › Todos", "/organos?vista=todos", (page: Page) => page.getByRole("table", { name: "Todos los órganos" })],
    [
      "Órganos › Reparto",
      "/organos?vista=reparto",
      (page: Page) => page.getByRole("heading", { name: "Concentración" }),
    ],
    [
      "la ficha de un órgano",
      `/organos/ficha?organo=${encodeURIComponent(SEED_LICITACION.organo)}`,
      (page: Page) => page.getByRole("region", { name: "Cifras" }),
    ],
  ] as const) {
    test(`${pantalla} cabe a lo ancho en el teléfono más estrecho y ninguna cifra se corta`, async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 780 });
      await page.goto(ruta);
      await expect(listo(page)).toBeVisible({ timeout: 20_000 });

      // Lo que no cabe ensancha la caja con scroll de la vista, no el documento.
      // Las pestañas sí se desplazan de lado, a propósito.
      const anchas = await page
        .locator("#main-content, #main-content :not([role=tablist])")
        .evaluateAll((cajas) =>
          cajas
            .filter((el) => /auto|scroll/.test(getComputedStyle(el).overflowY) && el.scrollWidth > el.clientWidth + 1)
            .map((el) => el.className),
        );
      expect(anchas).toEqual([]);
      await expectDocumentFits(page);

      const cortadas = await page
        .locator('[data-slot="stat-valor"]')
        .evaluateAll((cifras) => cifras.filter((el) => el.scrollWidth > el.clientWidth).map((el) => el.textContent));
      expect(cortadas).toEqual([]);
    });
  }

  test("watchlist mantiene visibles sus dos modos de trabajo", async ({ page }) => {
    // Los 274 px de desborde no eran de la watchlist sino de la barra de
    // ámbito en su rama «no aplica» (sin `overflow-x-auto`, ~650 px de
    // rótulo y utilidades). Arreglada la barra, el `fixme` sale (2026-09-18).
    await page.goto("/mi-watchlist");
    const vigilancia = page.getByRole("tab", { name: "Vigilancia" });
    const favoritos = page.getByRole("tab", { name: "Favoritos" });

    for (const tab of [vigilancia, favoritos]) {
      await expect(tab).toBeVisible();
      await expect(tab).toBeInViewport();
      const box = await tab.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.height).toBeGreaterThanOrEqual(24);
    }
    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
  });

  test("los días de la agenda caben en la pantalla y no desbordan el documento", async ({ page }) => {
    await page.goto("/mi-pipeline");
    const dias = page.getByRole("group", { name: "Los próximos 14 días" }).getByRole("button");
    // Siete a la vista; los otros siete, tras su botón.
    await expect(dias).toHaveCount(7, { timeout: 20_000 });
    for (const dia of await dias.all()) await expect(dia).toBeInViewport({ ratio: 1 });
    await page.getByRole("button", { name: "7 días más" }).click();
    await expect(dias).toHaveCount(14);

    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
  });

  test("la lista de la agenda usa fichas móviles y no desborda el documento", async ({ page }) => {
    // Las fichas móviles de la agenda existen (`agenda-fila.tsx`, `md:contents`)
    // y el desborde que quedaba era el mismo de la barra de ámbito que el test
    // de la watchlist. `fixme` retirado el 2026-09-18.
    //
    // La lista se monta diciendo «Cargando agenda…». Que se vaya no basta: si la
    // petición falla también se va, con la lista entera, y por eso se vuelve a
    // exigir la lista.
    const filas = page.locator('[data-slot="agenda-filas"]');
    await page.goto("/mi-pipeline?lista=1");
    await expect(filas).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("Cargando agenda…")).toBeHidden({ timeout: 20_000 });
    await expect(filas).toBeVisible();

    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
  });

  test("Renovaciones, la otra pestaña de la agenda, tampoco desborda", async ({ page }) => {
    await page.goto("/mi-pipeline?vista=renovaciones");
    await expect(page.getByRole("combobox", { name: "Horizonte de vencimiento" })).toBeVisible({ timeout: 20_000 });

    await expectDocumentFits(page);
    await expectDocumentFitsVertically(page);
  });

  test("el ámbito es una fila que lo resume y abre el editor en una hoja", async ({ page }) => {
    // A 375 px la barra de escritorio medía ~830 px y se desplazaba: los chips
    // y «Exportar» quedaban fuera. Ahora es una fila con el resumen, sin
    // scroll, y lo demás va en una hoja inferior. El chip y el filtro que el
    // Radar no aplica salen de la URL, no del seed.
    await page.goto("/radar?tecnologia=SAP&ccaa=Madrid");
    const barra = page.locator('[data-slot="barra-ambito"]');
    const fila = barra.getByRole("button", { name: /^Ámbito/ });
    await expect(fila).toContainText("Tecnología SAP");
    await expect(fila).toContainText("1 no aplica");
    expect(await cajaDelAmbito(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await expectDocumentFits(page);

    await fila.click();
    const hoja = page.getByRole("dialog", { name: "Ámbito" });
    await expect(hoja.getByRole("button", { name: "Quitar tecnología SAP" })).toBeVisible();
    await expect(hoja.getByRole("button", { name: "Exportar" })).toBeVisible();
    // Quitar el filtro que no aplica se queda en la hoja y cambia la URL.
    await hoja.getByRole("button", { name: "Quitarlo" }).click();
    await expect(page).not.toHaveURL(/ccaa=/);
    await hoja.getByRole("button", { name: /^Ver / }).click();
    await expect(hoja).toBeHidden();
  });

  test("el aviso de «no aplica» cabe en la barra en una sola línea", async ({ page }) => {
    // Con un filtro activo en una pantalla que no lo aplica, el aviso encogía
    // hasta su palabra más larga: nueve líneas (144 px) en una barra de 52,
    // que las recortaba —se leía «no aplica en esta»— y se desplazaba en
    // vertical.
    await page.goto("/mi-watchlist?ccaa=Madrid");
    const barra = page.locator('[data-slot="barra-ambito"]');
    await expect(barra.getByText(/El ámbito global no aplica en esta pantalla/)).toBeVisible();

    const desbordeVertical = await cajaDelAmbito(page).evaluate((el) => el.scrollHeight - el.clientHeight);
    expect(desbordeVertical).toBeLessThanOrEqual(1);
    await expectDocumentFits(page);
  });
});

/**
 * El Resumen es un mapa con cosas puestas encima en absoluto, y desde `md` la
 * barra de ámbito flota sobre él. Lo que puede salir mal es que algo se salga de
 * lado o que una cosa tape a otra. Desde 1024 el mapa va tumbado; por debajo, de
 * pie.
 */
test.describe("Resumen", () => {
  for (const viewport of [
    ESCRITORIO,
    { width: 1024, height: 768 },
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
  ]) {
    test(`a ${viewport.width} px cabe a lo ancho y se ven la frase, el botón y las puertas`, async ({ page }) => {
      const expectNadaDesborda = async () => {
        const desbordeMain = await page.locator("#main-content").evaluate((el) => el.scrollWidth - el.clientWidth);
        expect(desbordeMain).toBeLessThanOrEqual(1);
        await expectDocumentFits(page);
        await expectDocumentFitsVertically(page);
      };

      await page.setViewportSize(viewport);
      await page.goto("/resumen");
      // Con la carta puesta: sin ella no hay nada que desborde.
      await expect(page.getByRole("group", { name: "Carta de cierres" })).toBeVisible({ timeout: 20_000 });

      const titular = page.getByRole("heading", { level: 1 });
      const barra = page.locator('[data-slot="barra-ambito"]');
      await expect(titular).toContainText("12 en plazo");
      await expect(titular).toBeInViewport({ ratio: 1 });
      await expect(barra.getByRole("button", { name: "Preguntar" })).toBeInViewport({ ratio: 1 });
      const cajaBarra = (await barra.boundingBox())!;
      expect((await titular.boundingBox())!.y).toBeGreaterThanOrEqual(cajaBarra.y + cajaBarra.height);

      // `trial`: comprueba que el clic llegaría, o sea, que nada lo tapa.
      const boton = page.getByRole("link", { name: "Elegir en el Radar" });
      await expect(boton).toBeInViewport({ ratio: 1 });
      await boton.click({ trial: true });
      await expectNadaDesborda();

      // A una cuenta nueva los primeros pasos le ocupan el sitio de las puertas.
      await page.getByRole("button", { name: "Ocultar los primeros pasos" }).click();
      const puertas = page.getByRole("navigation", { name: "Sigue en" });
      for (const destino of ["Agenda", "Radar", "Oportunidades", "Licitaciones"]) {
        await puertas.getByRole("link", { name: new RegExp(`${destino}$`) }).click({ trial: true });
      }
      await expectNadaDesborda();
    });
  }
});

/**
 * Poco alto: un portátil de 1366×768 con el escalado de Windows al 125 % deja
 * un viewport de ~1093×520. El rail entra en scroll, y el rótulo `sr-only` de
 * cada destino colgaba del `<nav>` y no de esa caja: los últimos caían bajo el
 * pliegue y el documento scrolleaba (605 px a 1280×600 con los 16 espacios de
 * un administrador). El usuario demo ve 14; con el mismo espaciado, su último
 * rótulo queda hacia y=541, bajo los 520 de este viewport.
 */
test.describe("Poco alto (1100×520)", () => {
  test.use({ viewport: { width: 1100, height: 520 } });

  test("los rótulos del rail no alargan el documento", async ({ page }) => {
    await page.goto("/mi-watchlist");
    await expect(page.getByRole("navigation", { name: "Espacios" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Vigilancia" })).toBeVisible({ timeout: 20_000 });

    await expectDocumentFitsVertically(page);
  });

  test("el rail trae a la vista el destino activo, por encima del desvanecido", async ({ page }) => {
    // Equipo va en el último grupo: a este alto quedaba bajo el pliegue y nada
    // decía dónde estabas.
    await page.goto("/equipo");
    const activo = page.getByRole("navigation", { name: "Espacios" }).locator('[aria-current="page"]');
    await expect(activo).toHaveText("Equipo", { timeout: 20_000 });
    await expect
      .poll(() =>
        activo.evaluate((el) => {
          const caja = el.parentElement!.getBoundingClientRect();
          return caja.bottom - 16 - el.getBoundingClientRect().bottom;
        }),
      )
      .toBeGreaterThanOrEqual(-1);
  });
});

/**
 * La tableta en vertical, el primer ancho con rail. La tabla del Radar empezaba
 * en `md`: sus columnas y huecos suman ~766 px, y con el rail de 92 quedan 676,
 * así que `#main-content` desbordaba 133 px en horizontal —la cabecera, la
 * barra de controles y la lista se desplazaban de lado juntas—. Desde el
 * 2026-09-27 la tabla empieza en `lg` y aquí va la ficha; el inspector sigue
 * siendo un `Sheet`, con «Ver ficha» en cada una.
 */
test.describe("Tableta vertical (768×1024)", () => {
  test.use({ viewport: { width: 768, height: 1024 } });

  test("el Radar es ficha, no desborda de lado y abre el inspector como panel", async ({ page }) => {
    await page.goto("/radar");
    const fila = page.locator("[data-active]").filter({ hasText: SEED_LICITACION.tituloRadar }).first();
    await expect(fila).toBeVisible({ timeout: 20_000 });

    // Sin cabecera de columnas: es la ficha, no la tabla. Montada pero oculta;
    // sin el `toHaveCount`, un `data-slot` renombrado pasaría en vacío.
    const cabecera = page.locator('[data-slot="radar-cabecera"]');
    await expect(cabecera).toHaveCount(1);
    await expect(cabecera).toBeHidden();

    // La lista primero, como en móvil: es `overflow-y-auto`, así que lo que
    // desborde dentro se queda ahí y `#main-content` no lo vería.
    const lista = await page.locator('[data-slot="radar-lista"]').evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(lista).toBeLessThanOrEqual(1);
    const main = await page.locator("#main-content").evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(main).toBeLessThanOrEqual(1);
    await expectDocumentFits(page);

    // En la ficha las acciones están a la vista en todas las filas, y la
    // lectura sin salir de la consola sigue siendo el `Sheet`.
    await fila.getByRole("button", { name: /^Ver ficha de / }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
  });

  test("mientras llegan la hoja y el diálogo del Radar, la lista sigue a la vista", async ({ page }) => {
    // Sin descarga retenida no se ve: un `dynamic` sin frontera propia cambia la pantalla por su esqueleto.
    let soltar = () => {};
    const suelto = new Promise<void>((resolver) => (soltar = resolver));
    const retenidos: string[] = [];
    await page.route("**/_next/static/**/*.js", async (ruta) => {
      const respuesta = await ruta.fetch();
      const pieza = (await respuesta.text()).match(/Ficha de la señal|Restaurar las descartadas/)?.[0];
      if (pieza) {
        retenidos.push(pieza);
        await suelto;
      }
      await ruta.fulfill({ response: respuesta });
    });
    await page.goto("/radar");
    await expect.poll(() => retenidos, { timeout: 20_000 }).toEqual(["Ficha de la señal"]);
    const fila = page.locator("[data-active]").filter({ hasText: SEED_LICITACION.tituloRadar }).first();
    await expect(fila).toBeVisible();

    const descartadas = page.getByRole("button", { name: /^Descartadas\b/ });
    await descartadas.press("Enter");
    await expect.poll(() => retenidos).toHaveLength(2);
    await expect(descartadas).toBeFocused();

    soltar();
    await page.getByRole("button", { name: /^Bandeja\b/ }).click();
    await fila.getByRole("button", { name: /^Ver ficha de / }).click();
    await expect(page.getByRole("dialog", { name: "Ficha de la señal" })).toBeVisible();
  });

  for (const [plazo, ordena] of [
    ["abiertas", "Score"],
    ["cerradas", "Cierre"],
    ["todas", "Publicación"],
  ]) {
    test(`Licitaciones, «${plazo}»: la tabla cabe y la columna que ordena se ve`, async ({ page }) => {
      await page.goto(`/detalle?plazo=${plazo}`);
      const columna = page.getByRole("columnheader", { name: new RegExp(ordena) });
      await expect(columna).toBeVisible({ timeout: 20_000 });
      // Lo que pide la tabla y no lo que mide: 10 px menos, los de la barra de desplazamiento de un escritorio.
      const sobra = await page
        .getByRole("table")
        .evaluate((el) => parseFloat(getComputedStyle(el).minWidth) - (el.parentElement!.clientWidth - 10));
      expect(sobra).toBeLessThanOrEqual(0);
    });
  }
});

/**
 * La franja `lg`–`xl`, donde la tabla ya está pero el inspector sigue siendo un
 * `Sheet` y cada fila lleva un cuarto botón («Ver ficha»). El E2E de
 * accesibilidad corre a 1280, que ya es `xl` y enseña tres: el desborde de esta
 * franja no lo veía nadie.
 */
test.describe("Tableta horizontal (1024×768)", () => {
  test.use({ viewport: { width: 1024, height: 768 } });

  test("las acciones de la fila activa caben en su columna y no pisan Plazo", async ({ page }) => {
    await page.goto("/radar");
    // `[data-active]` solo lo emite `radar-fila.tsx`; ver
    // `seleccionarFilaDelRadar`. Hay que seleccionarla: las acciones de una
    // fila inactiva son `inert` y no están en el árbol de accesibilidad.
    const fila = page.locator("[data-active]").filter({ hasText: SEED_LICITACION.tituloRadar }).first();
    await expect(fila).toBeVisible({ timeout: 20_000 });
    await fila.locator('[data-slot="radar-fila-seleccion"]').click();
    await expect(fila).toHaveAttribute("data-active", "true");

    const acciones = fila.locator('[data-slot="radar-acciones"]');
    // Sin el cuarto botón la medida pasaría con la columna de 140 px de `xl`.
    await expect(acciones.getByRole("button", { name: /^Ver ficha de / })).toBeVisible();
    // Esperar a que acabe el `slide-in-from-right` de la fila activa: con el
    // `translate` a medias las cajas salen corridas.
    await acciones.evaluate((el) => Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished)));

    // La celda es el propio bloque: es hijo directo de la rejilla y toma el
    // ancho de la pista. El desborde de `justify-end` sale por la izquierda,
    // que `scrollWidth` no cuenta, así que se comparan cajas.
    const celda = await acciones.boundingBox();
    expect(celda).not.toBeNull();
    const botones = acciones.getByRole("button");
    await expect(botones).toHaveCount(4);
    for (const boton of await botones.all()) {
      const caja = await boton.boundingBox();
      expect(caja).not.toBeNull();
      expect(caja!.x).toBeGreaterThanOrEqual(celda!.x - 0.5);
      expect(caja!.x + caja!.width).toBeLessThanOrEqual(celda!.x + celda!.width + 0.5);
      // WCAG 2.5.8 / axe `target-size`: que el arreglo no sea encoger botones.
      expect(caja!.width).toBeGreaterThanOrEqual(24);
      expect(caja!.height).toBeGreaterThanOrEqual(24);
    }
  });
});

/**
 * El portátil donde se midió: 1366 ya es `xl`, y ahí el inspector del Radar va
 * anclado en una columna de 432 px fijos. Con sus cinco acciones en una fila
 * (desde que entró «Comparar», #317) la barra pedía 460 px: «Abrir
 * oportunidad» se partía en dos líneas, el enlace a la fuente quedaba fuera, y
 * la barra horizontal que eso abría en `#main-content` sumaba 10 px al alto
 * del documento (778 de 768), así que la rueda desplazaba la página entera.
 */
test.describe("Portátil (1366×768)", () => {
  test.use({ viewport: { width: 1366, height: 768 } });

  test("el rail enseña todos los destinos sin desplazarlo", async ({ page }) => {
    // Lo que le queda a la página en un portátil de 768 con las barras del navegador.
    await page.setViewportSize({ width: 1366, height: 660 });
    await page.goto("/mi-watchlist");
    const destinos = page.getByRole("navigation", { name: "Espacios" }).getByRole("link");
    await expect(destinos.filter({ hasText: "Equipo" })).toBeVisible();
    for (const destino of await destinos.all()) {
      await expect(destino).toBeInViewport({ ratio: 1 });
      expect((await destino.boundingBox())!.height).toBeGreaterThanOrEqual(24);
    }
  });

  test("las acciones del inspector del Radar caben en su columna y no alargan el documento", async ({ page }) => {
    await page.goto("/radar");
    // La franja de primer uso del ámbito (`ambito-intro.tsx`) suma su propio
    // alto al documento en escritorio, y el `storageState` del setup no trae
    // `localStorage`, así que sale siempre. Se cierra como lo haría una
    // persona: si no, el alto del documento no dice nada del inspector.
    await page.getByRole("button", { name: "Entendido, no volver a mostrar" }).click();

    const fila = page.locator("[data-active]").filter({ hasText: SEED_LICITACION.tituloRadar }).first();
    await expect(fila).toBeVisible({ timeout: 20_000 });
    await fila.locator('[data-slot="radar-fila-seleccion"]').click();
    await expect(fila).toHaveAttribute("data-active", "true");

    const acciones = page.locator('[data-slot="radar-inspector-acciones"]');
    // El seed no trae `url`, y sin el enlace de 34 px la fila de antes cabía
    // (386 de 396 px útiles): solo la delataba «Abrir oportunidad» partido.
    // «En comparación» es la etiqueta más ancha que se alcanza sin escribir en
    // la BD —la bandeja de comparación vive en memoria— y con ella la fila de
    // antes se salía de la columna también aquí.
    await acciones.getByRole("button", { name: "Comparar" }).click();
    await expect(acciones.getByRole("button", { name: "En comparación" })).toBeVisible();

    const columna = await acciones.boundingBox();
    expect(columna).not.toBeNull();
    for (const control of await acciones.locator("button, a, select").all()) {
      const caja = await control.boundingBox();
      expect(caja).not.toBeNull();
      expect(caja!.x).toBeGreaterThanOrEqual(columna!.x - 0.5);
      expect(caja!.x + caja!.width).toBeLessThanOrEqual(columna!.x + columna!.width + 0.5);
    }

    // Que quepa no puede ser a costa de partir la acción principal: con 95 px
    // su texto iba en dos líneas dentro de un botón de 34 de alto.
    const lineasAbrir = await acciones.getByRole("button", { name: "Abrir oportunidad" }).evaluate((el) => {
      const texto = [...el.childNodes].find((nodo) => nodo.nodeType === Node.TEXT_NODE && nodo.textContent?.trim());
      const rango = document.createRange();
      rango.selectNodeContents(texto!);
      return rango.getClientRects().length;
    });
    expect(lineasAbrir).toBe(1);

    // La fila «Más tarde», en una línea: «Posponer» caía solo a la siguiente,
    // lejos del plazo que manda. El mensaje lleva los anchos porque el margen
    // lo decide este Chromium de Linux, que redondea cada glifo a píxel entero:
    // a 12 px la fila cabía en Windows y aquí no.
    const masTarde = acciones.getByRole("group", { name: "Más tarde" });
    const silenciar = await masTarde.getByRole("button", { name: /^Silenciar/ }).boundingBox();
    const posponer = await masTarde.getByRole("button", { name: "Posponer" }).boundingBox();
    const anchos = await masTarde.evaluate((el) =>
      [...el.querySelectorAll("button, label, select")]
        .map((hijo) => hijo.getBoundingClientRect().width.toFixed(1))
        .join(" + "),
    );
    expect(Math.abs(posponer!.y - silenciar!.y), `«Más tarde» mide ${anchos} px, más los huecos`).toBeLessThanOrEqual(
      0.5,
    );

    const desbordeMain = await page.locator("#main-content").evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(desbordeMain).toBeLessThanOrEqual(1);

    const documento = await page.evaluate(() => ({
      ancho: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      alto: document.documentElement.scrollHeight - document.documentElement.clientHeight,
    }));
    expect(documento.ancho).toBeLessThanOrEqual(1);
    expect(documento.alto).toBeLessThanOrEqual(1);
  });
});

test.describe("Escritorio (1440×900)", () => {
  test.use({ viewport: ESCRITORIO });

  test("el rail de espacios sustituye a la barra inferior", async ({ page }) => {
    await page.goto("/resumen");

    await expect(page.getByRole("navigation", { name: "Espacios" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Navegación principal" })).toBeHidden();
  });

  test("con el ámbito lleno, la barra se desplaza en vez de montar los chips encima", async ({ page }) => {
    // También en escritorio: con cinco chips el contenedor encogía y los chips
    // tapaban el recuento, «Vistas» y parte de «Buscar». Van seis, y salen de la
    // URL, no del seed: sobra margen para que la barra no quepa aunque el
    // recuento y el «sync» midan distinto con otros datos. En Competencia, que los
    // aplica todos y lleva la barra entera: la del Resumen va sin recuento ni
    // «Exportar».
    const ambito = new URLSearchParams({
      q: "mantenimiento evolutivo del ERP",
      ccaa: "Madrid,Galicia,Cantabria",
      tecnologia: "SAP",
      importe_min: "100000",
    });
    await page.goto(`/competencia?${ambito}`);
    await expectChipsDelAmbitoSinSolape(page);
    await expectDocumentFits(page);
  });

  // Desde `xl` la ficha se ancla y se lleva 512 px: a la barra le quedan de 676 a
  // 772. En Competencia, que tiene el ámbito entero y «Exportar».
  for (const ancho of [1280, 1366, 1440]) {
    for (const [caso, ambito] of [
      ["sin chips", ""],
      ["con chips", "ccaa=Madrid,Galicia&tecnologia=SAP&"],
    ]) {
      test(`con la ficha anclada a ${ancho} px y ${caso}, Buscar, Exportar y la campana siguen a la vista`, async ({
        page,
      }) => {
        await page.setViewportSize({ width: ancho, height: 768 });
        await page.goto(`/competencia?${ambito}ver=${SEED_LICITACION.id}`);
        await expect(page.getByRole("heading", { name: SEED_LICITACION.titulo })).toBeVisible({ timeout: 20_000 });
        // La ficha desplaza la pantalla, no se superpone: si no, no habría barra estrecha que medir.
        const barra = page.locator('[data-slot="barra-ambito"]');
        await expect.poll(async () => (await barra.boundingBox())!.width).toBeLessThan(800);

        await expectUtilidadesALaVista(page);
        await expectDocumentFits(page);
      });
    }
  }

  // La franja de primer uso del ámbito sale en toda pantalla con ámbito, menos en
  // el Resumen, hasta que se cierra, y el E2E no la cierra. Mientras las pantallas
  // medían `100vh` menos el cromo que conocían, la franja no entraba en la cuenta
  // y alargaba el documento su alto (84px a 1366×768 en el Radar): la rueda sobre
  // la cabecera o el rail bajaba la página entera en la primera visita. Por eso
  // las medidas de alto de escritorio se hacían en Mi Watchlist, que no aplica
  // el ámbito. Cada test comprueba que la franja está: sin ella pasaría en vacío.
  const franjaDePrimerUso = (page: import("@playwright/test").Page) => page.locator('[data-slot="ambito-intro"]');

  test("el Resumen llena el alto entero y no lleva la franja, que le taparía el titular", async ({ page }) => {
    await page.goto("/resumen");
    await expect(page.getByRole("group", { name: "Carta de cierres" })).toBeVisible({ timeout: 20_000 });
    await expect(franjaDePrimerUso(page)).toHaveCount(0);

    await expectPantallaLlenaElAlto(page);
  });

  test("Licitaciones llena el alto entero y no lleva la franja: no tiene barra de ámbito", async ({ page }) => {
    await page.goto(`/detalle?lic=${SEED_LICITACION.id}`);
    await expect(page.getByText(SEED_LICITACION.titulo).first()).toBeVisible({ timeout: 20_000 });
    await expect(franjaDePrimerUso(page)).toHaveCount(0);

    await expectPantallaLlenaElAlto(page);
  });

  test("una tecnología estimada de nombre largo no ensancha la tabla de Licitaciones", async ({ page }) => {
    // El «(estimada)» para lectores de pantalla se salía de su valor recortado y
    // ensanchaba la lista 30 px. El seed no trae ninguna: se pone en la respuesta de las
    // cerradas, que pide el navegador; la de las abiertas llega del servidor.
    await page.route("**/api/v1/licitaciones/fuera-de-plazo*", async (route) => {
      const respuesta = await route.fetch();
      const datos = await respuesta.json();
      const todas = (valor: number | null) => datos.id_externo.map(() => valor);
      datos.tecnologia = { valores: [], filas: todas(null) };
      datos.ml_tech_principal = { valores: ["CLOUD_INFRA"], filas: todas(0) };
      await route.fulfill({ response: respuesta, json: datos });
    });
    await page.goto("/detalle?plazo=cerradas&cols=tecnologia,importe,cierre");
    const estimada = page.getByRole("row").getByText("(estimada)").first();
    await expect(estimada).toBeAttached({ timeout: 20_000 });
    const desborde = await estimada.evaluate((el) => {
      let caja: HTMLElement = el.parentElement!;
      while (!/auto|scroll/.test(getComputedStyle(caja).overflowY)) caja = caja.parentElement!;
      return caja.scrollWidth - caja.clientWidth;
    });
    expect(desborde).toBeLessThanOrEqual(1);
    // Ir hasta el texto oculto no corre el nombre dentro de su recorte.
    await estimada.scrollIntoViewIfNeeded();
    expect(await estimada.evaluate((el) => el.parentElement!.scrollLeft)).toBe(0);
  });

  for (const width of [1440, 1100]) {
    test(`a ${width} px, las filas compactas de Licitaciones son de una línea`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/detalle");
      // Las de licitaciones: la de «Ver más» es más alta a propósito.
      const filas = page.locator("tbody tr").filter({ has: page.getByRole("checkbox") });
      await expect(filas.first()).toBeVisible({ timeout: 20_000 });
      await page.getByRole("button", { name: "Columnas", exact: true }).click();
      const compactas = page.getByRole("switch", { name: "Filas compactas" });
      await compactas.click();
      await expect(compactas).toBeChecked();
      // `h-9`. Una celda que se parte en dos líneas sube la fila a 40.
      expect(await filas.evaluateAll((todas) => Math.max(...todas.map((fila) => fila.clientHeight)))).toBe(36);
    });
  }

  test("el Radar llena el alto que le deja la franja de primer uso", async ({ page }) => {
    await page.goto("/radar");
    await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible({ timeout: 20_000 });
    await expect(franjaDePrimerUso(page)).toBeVisible();

    await expectPantallaLlenaElAlto(page);
  });

  test("al cerrar la franja, la pantalla gana exactamente su alto", async ({ page }) => {
    // Lo que demuestra que la pantalla ocupa lo que queda y no un alto
    // calculado aparte: crece lo que medía la franja, ni más ni menos.
    await page.goto("/radar");
    await expect(page.getByText(SEED_LICITACION.tituloRadar).first()).toBeVisible({ timeout: 20_000 });
    const franja = franjaDePrimerUso(page);
    const altoDe = async (locator: import("@playwright/test").Locator) => (await locator.boundingBox())!.height;
    const altoFranja = await altoDe(franja);
    const antes = await altoDe(page.locator("#main-content"));
    expect(altoFranja).toBeGreaterThan(0);

    // Cerrarla solo escribe `localStorage`, y el contexto del test lo descarta.
    await franja.getByRole("button", { name: "Entendido, no volver a mostrar" }).click();
    await expect(franja).toBeHidden();

    const despues = await altoDe(page.locator("#main-content"));
    expect(Math.abs(despues - antes - altoFranja)).toBeLessThanOrEqual(1);
    await expectPantallaLlenaElAlto(page);
  });
});
