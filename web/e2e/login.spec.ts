import { test, expect, type Page } from "@playwright/test";
import { DEMO_USER } from "./fixtures"; // Recorre CU-01 de docs/casos-de-uso.md.

/**
 * El login se prueba sin sesión previa: estos specs vacían el storageState que
 * el proyecto inyecta por defecto.
 *
 * Se fueron dos tests que no podían fallar: uno afirmaba
 * `expect(count).toBeGreaterThanOrEqual(0)` sobre el botón de Google (cierto
 * para cualquier número) y otro rellenaba credenciales, esperaba dos segundos
 * y comprobaba que el `body` seguía visible. En su lugar hay un login real y
 * un fallo real.
 */

test.use({ storageState: { cookies: [], origins: [] } });

test.describe("Formulario de acceso", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/login");
    // El build de producción sirve HTML antes de hidratar: sin esta espera,
    // Playwright puede pulsar "Iniciar sesión" mientras el `onSubmit` de React
    // todavía no está enganchado, el formulario se envía de forma nativa y la
    // página acaba en `/login?` en vez de ejecutar el handler.
    await page.waitForLoadState("networkidle");
  });

  test("el control de mostrar contraseña tiene objetivo táctil accesible", async ({ page }) => {
    const toggle = page.getByRole("button", { name: "Mostrar contraseña" });
    const box = await toggle.boundingBox();

    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThanOrEqual(24);
    expect(box!.height).toBeGreaterThanOrEqual(24);
  });

  test("credenciales válidas dejan sesión iniciada", async ({ page, context }) => {
    await page.getByLabel(/email|correo/i).fill(DEMO_USER.email);
    await page.locator("#password").fill(DEMO_USER.password);
    await page.getByRole("button", { name: /^Iniciar/i }).click();

    await expect(page).toHaveURL(/\/resumen/, { timeout: 20000 });

    // La cookie de sesión es opaca y httpOnly: se comprueba en el contexto,
    // no en `document.cookie`. Sin ella el resto de la aplicación es
    // inaccesible, así que es la aserción que importa.
    const cookies = await context.cookies();
    expect(cookies.map((c) => c.name)).toContain("session");
    expect(cookies.map((c) => c.name)).toContain("csrf_token");
  });

  test("una contraseña incorrecta muestra el error y no navega", async ({ page }) => {
    await page.getByLabel(/email|correo/i).fill(DEMO_USER.email);
    await page.locator("#password").fill("contraseña-incorrecta");
    await page.getByRole("button", { name: /^Iniciar/i }).click();

    // Se busca el mensaje que ve el usuario, no un rol ARIA concreto: si el
    // texto desaparece, da igual que el contenedor siga ahí.
    await expect(page.getByText(/credenciales incorrectas|demasiados intentos/i)).toBeVisible({
      timeout: 15000,
    });
    await expect(page.locator("#email")).toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#password")).toHaveAttribute("aria-describedby", /login-error/);
    await expect(page).toHaveURL(/\/login/);
  });
});

/**
 * La pestaña de "Crear cuenta" se ofrece siempre: el alta está abierta a quien
 * tiene el acceso concedido (RFC 2026-10-21-alta-con-contrasena-tras-concesion).
 * En producción la API responde 202 y manda el enlace de activación; en este
 * job corre en modo abierto (`ALLOW_SELF_REGISTRATION` en `ci.yml`) y responde
 * 201 con sesión. Lo que se comprueba aquí es la pantalla, igual en los dos.
 */
test.describe("Alta de cuenta", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/login");
    await page.waitForLoadState("networkidle");
  });

  test("la pestaña de registro revela el campo de confirmación", async ({ page }) => {
    await expect(page.locator("#confirm-password")).toHaveCount(0);
    await page.getByRole("tab", { name: /crear cuenta|sign up|registr/i }).click();
    await expect(page.locator("#confirm-password")).toBeVisible();
    await expect(page.getByRole("button", { name: /crear cuenta|sign up|registr/i })).toBeVisible();
    // El alta avisa antes de enviar de que hace falta el acceso concedido.
    await expect(page.getByText(/tiene que tener el acceso concedido/i)).toBeVisible();
  });
});

/**
 * ¿Pinta el fondo lo mismo dos fotogramas después? `true` es que está quieto.
 * Se espera con `requestAnimationFrame`, que es el reloj con el que se mueve.
 */
function fondoQuieto(page: Page): Promise<boolean> {
  return page.locator('canvas[aria-hidden="true"]').evaluate(async (lienzo: HTMLCanvasElement) => {
    const antes = lienzo.toDataURL();
    await new Promise((seguir) => requestAnimationFrame(() => requestAnimationFrame(seguir)));
    return lienzo.toDataURL() === antes;
  });
}

/**
 * La red de partículas del marco: lo que se mueve solo se puede parar (WCAG
 * 2.2.2) y no se mueve si el sistema pide menos movimiento.
 */
test.describe("Fondo en movimiento", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/login");
    await page.waitForLoadState("networkidle");
  });

  test("se puede pausar y reanudar", async ({ page }) => {
    await expect.poll(() => fondoQuieto(page), { message: "la red no se mueve" }).toBe(false);

    await page.getByRole("button", { name: "Pausar fondo" }).click();
    await expect(page.getByRole("button", { name: "Reanudar fondo" })).toBeVisible();
    expect(await fondoQuieto(page), "en pausa la red sigue moviéndose").toBe(true);

    await page.getByRole("button", { name: "Reanudar fondo" }).click();
    await expect.poll(() => fondoQuieto(page), { message: "la red no se reanuda" }).toBe(false);
  });

  test("con «reducir movimiento» queda quieto y no ofrece pausa", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });

    await expect(page.getByRole("button", { name: "Pausar fondo" })).toHaveCount(0);
    expect(await fondoQuieto(page), "la red se mueve con reducir movimiento").toBe(true);
  });
});
