import { test, expect, type Locator, type Page } from "./base";
import AxeBuilder from "@axe-core/playwright";
import { PRESUPUESTO_RECORRIDO_MS, test as testConCuentaNueva } from "./cuenta-desechable";
import { SEED_LICITACION } from "./fixtures";

/**
 * Ids duplicados en **cualquier momento** de la carga, no solo al final.
 *
 * Mientras React revela por streaming, un boundary puede tener en el DOM su
 * fallback y su contenido a la vez (`<div hidden id="S:n">`). Si comparten id,
 * el duplicado dura lo que tarda la revelación: mirarlo una vez, al final, lo
 * pillaba o no según el reloj del runner (así salió `new-org-name` en
 * `/equipo`, como flaky). El observador se instala antes que la página.
 */
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    const vistos = new Set<string>();
    (window as unknown as { __idsDuplicados: Set<string> }).__idsDuplicados = vistos;
    const mirar = () => {
      const cuenta = new Map<string, number>();
      for (const elemento of document.querySelectorAll("[id]")) {
        cuenta.set(elemento.id, (cuenta.get(elemento.id) ?? 0) + 1);
      }
      for (const [id, n] of cuenta) if (n > 1) vistos.add(id);
    };
    new MutationObserver(mirar).observe(document, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["id"],
    });
  });
});

async function expectBasicAccessibility(page: Page): Promise<void> {
  await expect(page.locator("html")).toHaveAttribute("lang", "es");
  await expect(page.locator("main#main-content")).toHaveCount(1);
  await expect(page.locator('a[href="#main-content"]')).toHaveCount(1);
  // Cada pantalla pinta el suyo: ni ninguno, ni otro oculto en el marco.
  await expect(page.locator("h1")).toHaveCount(1);

  const duplicateIds = await page.locator("[id]").evaluateAll((elements) => {
    const counts = new Map<string, number>();
    for (const element of elements) {
      counts.set(element.id, (counts.get(element.id) ?? 0) + 1);
    }
    return [...counts.entries()].filter(([, count]) => count > 1).map(([id]) => id);
  });
  expect(duplicateIds).toEqual([]);
  const duranteLaCarga = await page.evaluate(() => [
    ...((window as unknown as { __idsDuplicados?: Set<string> }).__idsDuplicados ?? []),
  ]);
  expect(duranteLaCarga, "ids duplicados en algún momento de la carga").toEqual([]);

  const unnamedControls = await page
    .locator('button, input:not([type="hidden"]), select, textarea, [role="button"], [role="combobox"]')
    .evaluateAll((elements) =>
      elements.flatMap((element) => {
        // Fuera del árbol de accesibilidad → WCAG 4.1.2 no le exige nombre.
        // El caso concreto que lo motiva: Radix renderiza junto a cada
        // Checkbox y Switch un `<input>` nativo oculto para que el control
        // participe en el envío del formulario, y lo marca `aria-hidden="true"`
        // con `tabindex="-1"` precisamente para que ningún lector de pantalla
        // lo vea. Exigirle nombre convertía ese patrón correcto en un rojo, y
        // un gate que falla sobre lo que está bien hecho se acaba desactivando
        // entero — que es como se pierden los hallazgos de verdad.
        if (element.closest('[aria-hidden="true"]')) {
          return [];
        }
        const labelledBy = element.getAttribute("aria-labelledby");
        const labelledText = labelledBy
          ? labelledBy
              .split(/\s+/)
              .map((id) => document.getElementById(id)?.textContent ?? "")
              .join(" ")
          : "";
        const htmlElement = element as HTMLElement;
        const input = element as HTMLInputElement;
        const labelText = input.labels ? [...input.labels].map((label) => label.textContent ?? "").join(" ") : "";
        const name = [
          element.getAttribute("aria-label"),
          labelledText,
          labelText,
          // Un `<g role="button">` del mapa del Resumen es SVG: no tiene `innerText`.
          htmlElement.innerText ?? element.textContent,
          input.value && input.type === "submit" ? input.value : "",
        ]
          .filter(Boolean)
          .join(" ")
          .trim();
        return name ? [] : [element.outerHTML.slice(0, 180)];
      }),
    );
  expect(unnamedControls).toEqual([]);

  // axe mide el color **computado en ese instante**, opacidad incluida. La
  // entrada del hero de la portada (`ENTRADA_HERO`: fade de 500 ms escalonado
  // 60 ms por hijo) y la de los toasts de Sonner seguían a media opacidad
  // cuando corría el análisis, y axe daba por bajo contraste un texto que en
  // reposo pasa de sobra (más de 6:1 todos). Qué nodos caían cambiaba de un
  // reintento a otro —la firma de medir una transición—. Se espera a que
  // acaben las animaciones **finitas**; las infinitas (`animate-ping`,
  // `tf-shimmer`, spinners) no terminan nunca y se ignoran, y un techo de 3 s
  // impide que una animación en pausa cuelgue el test.
  await page.evaluate(async () => {
    const finitas = document.getAnimations().filter((animacion) => {
      const fin = animacion.effect?.getComputedTiming().endTime;
      return typeof fin === "number" && Number.isFinite(fin);
    });
    await Promise.race([
      Promise.all(finitas.map((animacion) => animacion.finished.catch(() => undefined))),
      new Promise((resolve) => setTimeout(resolve, 3_000)),
    ]);
  });

  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    // Sin `disableRules`: WCAG 2.2 AA entero bloquea.
    //
    // Hasta el 2026-09-18 había un ratchet de cuatro reglas desactivadas.
    // `nested-interactive` salió el 2026-09-08 (C7.1: la fila del Radar era un
    // `role="button"` con cinco botones dentro). Las otras tres salieron juntas:
    // `color-contrast` (rampa del tema claro más oscura para el texto sobre su
    // propio tinte y fuera las opacidades de texto), `scrollable-region-focusable`
    // (inspectores y lotes con `tabIndex={0}`) y `target-size` (la «×» del
    // ámbito, la estrella de Detalle y el «?» del glosario a 24×24).
    .analyze();
  const violations = result.violations.map((violation) => ({
    id: violation.id,
    impact: violation.impact,
    help: violation.help,
    helpUrl: violation.helpUrl,
    targets: violation.nodes.flatMap((node) => node.target),
  }));
  expect(violations).toEqual([]);
}

test.describe("Accesibilidad básica sin sesión", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("login conserva landmarks y nombres accesibles", async ({ page }) => {
    await page.goto("/login");
    await page.waitForLoadState("networkidle");
    await expectBasicAccessibility(page);
  });

  // La superficie pública faltaba entera en este fichero, y es la que ve un
  // desconocido: la portada, los índices y las páginas de evidencia. Van sin
  // sesión a propósito — con cookie, `/` redirige al dashboard y el barrido
  // se haría sobre la pantalla equivocada.
  for (const ruta of ["/", "/licitaciones", "/cpv", "/cobertura", "/metodologia", "/seguridad"]) {
    test(`${ruta} conserva landmarks y nombres accesibles`, async ({ page }) => {
      await page.goto(ruta);
      await expect(page.locator("main#main-content")).toBeVisible({ timeout: 20_000 });
      await expectBasicAccessibility(page);
    });
  }

  // La ficha pública que S5.8 pedía y faltaba (C7.2). Es la página que más
  // tráfico anónimo recibe —es la que indexa el buscador— y la única de la
  // superficie pública con contenido por expediente en vez de plantilla fija.
  //
  // La URL se **navega**, no se construye: es `/licitaciones/{ccaa}/{slug}/{ref}`
  // y hardcodearla ataría el test al slug de un expediente sembrado, que cambia
  // en cuanto cambie su título. Si el hub no tiene fichas, el test falla en el
  // `expect` con un mensaje que dice por qué, en vez de barrer una página vacía
  // y pasar en verde sin haber comprobado nada.
  test("una ficha pública conserva landmarks y nombres accesibles", async ({ page }) => {
    await page.goto("/licitaciones");
    const hub = page.locator('a[href^="/licitaciones/"]').first();
    await expect(hub, "el índice público no lista ninguna CCAA").toBeVisible({ timeout: 20_000 });
    await hub.click();
    // Sin esperar, `page.url()` daría aún el índice y se pulsaría otra vez el hub.
    await page.waitForURL(/\/licitaciones\/[^/]+\/?$/);

    // El hub de una CCAA enlaza también a las **otras** CCAA y a sí mismo, y
    // todos esos `href` empiezan por `/licitaciones/`. Un `.first()` sobre ese
    // prefijo elegía tantas veces un enlace lateral como una ficha, y entonces
    // la URL se quedaba en `/licitaciones/madrid`: eso —y no un fallo de la
    // página— es lo que dejaba el test en flaky. El filtro `hasNotText: ""`
    // que pretendía descartarlos no descarta nada: todo elemento contiene la
    // cadena vacía.
    //
    // La ficha es lo único que cuelga **por debajo** del hub, así que el
    // prefijo se deriva de la ruta en la que se acaba de aterrizar.
    const rutaHub = new URL(page.url()).pathname.replace(/\/$/, "");
    const ficha = page.locator(`main a[href^="${rutaHub}/"]`).first();
    await expect(ficha, `el hub ${rutaHub} no lista ninguna ficha`).toBeVisible({ timeout: 20_000 });
    await ficha.click();

    await expect(page.locator("main#main-content")).toBeVisible({ timeout: 20_000 });
    await expect(page).toHaveURL(/\/licitaciones\/[^/]+\/[^/]+\/[^/]+/);
    await expectBasicAccessibility(page);
  });
});

test.describe("Accesibilidad básica con sesión", () => {
  // S7.2: las pantallas de los formularios con esquema (el login va arriba,
  // sin sesión). La ficha de oportunidad no está: la semilla E2E no crea
  // ninguna, y su editor lo cubre `pursuit-editor-esquema.test.tsx`.
  for (const route of [
    "/radar",
    `/detalle?lic=${SEED_LICITACION.id}`,
    "/mi-watchlist",
    "/mi-pipeline",
    // La lista de la Agenda tuvo filas `role="button"` con botones dentro (nested-interactive).
    "/mi-pipeline?lista=1",
    "/mi-pipeline?vista=renovaciones",
    "/organos?vista=todos",
    "/organos?vista=reparto",
    `/organos/ficha?organo=${encodeURIComponent(SEED_LICITACION.organo)}`,
    "/investigador",
    "/investigador?consulta=sap",
    "/mi-perfil",
    "/mi-perfil?vista=avisos",
    "/mi-perfil?vista=cuenta",
    "/equipo",
    "/equipo?tab=organizacion#tecnologias",
    "/equipo?tab=metodo#informe",
    "/equipo?tab=actividad",
    "/equipo?tab=integraciones",
    "/ops",
  ]) {
    test(`${route} conserva landmarks y nombres accesibles`, async ({ page }) => {
      await page.goto(route);
      await expect(page.locator("main#main-content")).toBeVisible({ timeout: 20_000 });
      // `main` ya se ve con la pantalla a medio cargar: se miraría un esqueleto, y en
      // Equipo la pestaña marcada aún cambia al saberse el rol.
      await expect(page.locator("main .tf-shimmer")).toHaveCount(0, { timeout: 20_000 });
      await expectBasicAccessibility(page);
    });
  }

  // Aparte de las demás porque `main` ya se ve mientras el mapa espera sus
  // datos: sin esperar a la carta se miraría un esqueleto. Tumbada y de pie, y
  // con las puertas, que a una cuenta nueva le tapan los primeros pasos.
  for (const viewport of [
    { width: 1280, height: 720 },
    { width: 390, height: 844 },
  ]) {
    test(`/resumen a ${viewport.width} px conserva landmarks y nombres accesibles`, async ({ page }) => {
      await page.setViewportSize(viewport);
      await page.goto("/resumen");
      await expect(page.getByRole("group", { name: "Carta de cierres" })).toBeVisible({ timeout: 20_000 });
      await expectBasicAccessibility(page);

      await page.getByRole("button", { name: "Ocultar los primeros pasos" }).click();
      await expect(page.getByRole("navigation", { name: "Sigue en" })).toBeVisible();
      await expectBasicAccessibility(page);
    });

    testConCuentaNueva(
      `el alta con el NIF, a ${viewport.width} px, es accesible de Resumen a Equipo`,
      async ({ page }) => {
        testConCuentaNueva.setTimeout(PRESUPUESTO_RECORRIDO_MS);
        await page.setViewportSize(viewport);
        await page.goto("/resumen");
        const nif = page.getByLabel("NIF");
        await expect(nif).toBeVisible({ timeout: 20_000 });
        await nif.press("Enter");
        await expect(nif).toHaveAccessibleDescription("Escribe el NIF de tu empresa.");
        await expectBasicAccessibility(page);

        await nif.fill("B12345674"); // pragma: allowlist secret
        await nif.press("Enter");
        await expect(page.getByRole("button", { name: "Crear mi equipo" })).toBeVisible({ timeout: 20_000 });
        await expect(page.getByRole("checkbox", { name: "SAP", exact: true })).toBeVisible();
        await expectBasicAccessibility(page);
      },
    );
  }
});

/** Licitaciones, con la lista cargada y los filtros abiertos: `main` ya se ve antes. */
test.describe("Licitaciones: la lista y sus filtros", () => {
  for (const [viewport, abrir] of [
    [{ width: 1440, height: 900 }, "Añadir filtro"],
    [{ width: 390, height: 844 }, "Filtros"],
  ] as const) {
    for (const plazo of ["abiertas", "cerradas"]) {
      test(`las ${plazo}, a ${viewport.width} px, conservan landmarks y nombres accesibles`, async ({ page }) => {
        await page.setViewportSize(viewport);
        await page.goto(plazo === "abiertas" ? "/detalle" : `/detalle?plazo=${plazo}`);
        await expect(
          page.getByRole("heading", { level: 1, name: new RegExp(`^\\d+ licitaciones ${plazo}`) }),
        ).toBeVisible({ timeout: 20_000 });
        await expectBasicAccessibility(page);

        const panel = page.getByRole("dialog");
        await expect(async () => {
          await page.getByRole("button", { name: abrir }).first().click();
          await expect(panel).toBeVisible({ timeout: 2_000 });
        }).toPass({ timeout: 20_000 });
        await expectBasicAccessibility(page);
      });
    }
  }
});

/**
 * Por debajo de `md` Licitaciones se pinta en tarjetas sin cabecera, y «seleccionar
 * todas» vive en la barra de selección. En escritorio la da la casilla de la cabecera,
 * y repetirla sería ruido.
 *
 * Lo que se comprueba es el árbol de accesibilidad que calcula el navegador,
 * no lo que oye alguien con VoiceOver o TalkBack.
 */
test.describe("Licitaciones: «seleccionar todas»", () => {
  const TODAS = "Seleccionar todas las que se ven";
  const casillas = (page: Page) => page.getByRole("checkbox", { name: /^Seleccionar (?!todas)/ });

  // Las filas llegan pintadas del servidor (prefetch con hidratación): un clic
  // antes de que React enganche el handler se pierde. Se repite hasta que la
  // casilla figure marcada, en vez de esperar a que la red quede en reposo.
  async function marcar(casilla: Locator): Promise<void> {
    await expect(async () => {
      if ((await casilla.getAttribute("aria-checked")) !== "true") await casilla.click();
      await expect(casilla).toHaveAttribute("aria-checked", "true", { timeout: 1_000 });
    }).toPass({ timeout: 20_000 });
  }

  test.describe("en móvil (375×812)", () => {
    test.use({ viewport: { width: 375, height: 812 } });

    test("la barra de selección las marca todas", async ({ page }) => {
      await page.goto("/detalle");
      await marcar(casillas(page).first());
      const todas = page.getByRole("checkbox", { name: TODAS });
      await expect(todas).toBeVisible();
      await expect(todas).toBeInViewport({ ratio: 1 });
      await todas.click();
      const barra = page.getByRole("group", { name: "Selección" });
      await expect(barra.getByText(`${await casillas(page).count()} seleccionadas`)).toBeVisible();
      await expect(todas).toHaveAttribute("aria-checked", "true");
      await expectBasicAccessibility(page);
    });
  });

  test("en escritorio la cabecera nombra las columnas y lleva la única casilla de todas", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/detalle");
    await marcar(casillas(page).first());
    await expect(page.getByRole("columnheader", { name: /importe/i })).toBeVisible();
    await expect(page.getByRole("button", { name: "Exportar selección" })).toBeVisible();
    // Solo la casilla de la cabecera: la de la barra es de móvil.
    await expect(page.getByRole("checkbox", { name: TODAS })).toHaveCount(1);
  });
});
