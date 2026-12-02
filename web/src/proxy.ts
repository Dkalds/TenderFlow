/**
 * Proxy de borde: sesión de dashboard, CSP (con nonce salvo en lo
 * prerenderizado) y la paginación de los hubs públicos desde caché.
 */
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { destinoPaginaInterna, esRutaPaginacionInterna } from "@/lib/paginacion-hubs";
import { esPaginaPrerenderizada, esPaginaPublica } from "@/lib/rutas-publicas";

// Los recursos técnicos que viajan sin sesión. Las **páginas** públicas no
// están aquí: viven en `lib/rutas-publicas.ts`, que es la misma lista que leen
// `app/robots.ts` y `app/sitemap.ts`. Tenerlas por triplicado fue lo que dejó
// `/cobertura`, `/metodologia` y `/seguridad` publicadas y devolviendo un 307.
//
// `/locales` salió con la retirada de i18n (el producto es español-only): era
// una ruta exenta del control de sesión sin nada detrás.
//
// Los prefijos de SEO no están aquí por comodidad. El matcher de abajo sólo
// excluye `/api`, `/_next/static`, `/_next/image`, `favicon.ico` y el túnel
// de Sentry, así que
// `robots.txt`, `sitemap.xml` y las rutas de imagen de metadatos **entran** en
// el proxy, y sin exención devolvían un 307 a `/login`: Google no podía
// leer el robots ni el sitemap, y el unfurler de Slack/LinkedIn/WhatsApp
// recibía la pantalla de login en vez de la imagen Open Graph, de modo que
// cada enlace compartido de TenderFlow salía sin preview por muy correctos que
// fueran los meta tags.
//
// `"/sitemap"` cubre tanto `/sitemap.xml` como los `/sitemap/[id].xml` que
// genera `generateSitemaps` al particionar (el límite de Google son 50.000
// URLs por fichero).
const RECURSOS_PUBLICOS = [
  "/_next",
  // Telemetría de la plataforma: `/_vercel/insights/*` (Web Analytics) y
  // `/_vercel/speed-insights/*` (Core Web Vitals). El matcher de abajo excluye
  // `/_next/static` pero no `/_vercel`, así que sin esta línea el guard de
  // sesión las trata como ruta privada y devuelve un 307 a `/login`.
  //
  // A quien alcanza es justamente a quien nunca tiene cookie: el visitante
  // anónimo de la superficie pública. O sea que se perdían las páginas vistas
  // de las URLs indexables —el argumento entero de adquisición— y los dos
  // eventos que miden la conversión del embudo (`solicitar_acceso` y
  // `solicitud_acceso_resultado`, en `_components/`). Dentro del dashboard no
  // se notaba porque allí siempre hay sesión, que es lo que hacía el fallo
  // difícil de ver desde dentro del producto.
  "/_vercel",
  "/favicon.ico",
  "/spain-ccaa.json",
  "/robots.txt",
  "/sitemap",
  "/manifest.webmanifest",
  "/opengraph-image",
  "/twitter-image",
  "/icon",
  "/apple-icon",
];

function esRutaPublica(pathname: string): boolean {
  return esPaginaPublica(pathname) || RECURSOS_PUBLICOS.some((p) => pathname.startsWith(p));
}

/**
 * CSP de la respuesta. Con `nonce` (dashboard y `/login`) se mantiene la
 * política estricta de siempre; sin él (superficie prerenderizada) se cae al
 * modo `'unsafe-inline'`.
 *
 * `'unsafe-inline'` sólo cubre scripts **inline** — el atacante seguiría
 * necesitando inyectar HTML en la página para aprovecharlo, y estas rutas
 * renderizan exclusivamente contenido propio del backend, escapado por React.
 * El vector que sí quedaba abierto era el bloque `application/ld+json`, que se
 * inyecta con `dangerouslySetInnerHTML`: un título de expediente con
 * `</script>` cerraría el bloque de datos y abriría uno ejecutable. Por eso
 * `lib/jsonld.ts::serializarJsonLd` escapa `<` antes de serializar, y es esa
 * función —no la CSP— la que sostiene la garantía en lo prerenderizado.
 *
 * Nótese que `'unsafe-inline'` y `'self'` son **ignorados** por el navegador en
 * cuanto aparece `'strict-dynamic'`: las dos ramas son excluyentes, no
 * acumulativas.
 */
function buildCsp(nonce: string | null): string {
  const isDevelopment = process.env.NODE_ENV !== "production";
  // Solo fuera de producción: el selector del modo live de impeccable
  // (`.impeccable/live/config.json`) se sirve desde este puerto local. Con nonce
  // rige 'strict-dynamic', que ignora los hosts, así que ahí no basta.
  const liveDev = isDevelopment ? " http://localhost:8400" : ""; // fdi-allow:localhost-url — directiva CSP de desarrollo, no dato renderizado
  const scriptSrc = nonce
    ? `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDevelopment ? " 'unsafe-eval'" : ""}${liveDev}`
    : `script-src 'self' 'unsafe-inline'${isDevelopment ? " 'unsafe-eval'" : ""}${liveDev}`;
  return [
    "default-src 'self'",
    scriptSrc,
    // C2.8 — `'unsafe-inline'` sigue aquí, y no por olvido.
    //
    // En CSP nivel 3, en cuanto `style-src` lleva un nonce o un hash el
    // navegador **ignora** `'unsafe-inline'`. Medido el 2026-12-01 con el build
    // de producción y `style-src` solo con nonce, en claro y en oscuro: React
    // aplica por CSSOM los `style` de lo que pinta en el cliente, y eso no lo
    // gobierna `style-src` (recharts, heatmaps y tooltips: cero violaciones).
    // Lo que bloquea es lo que llega en el HTML o en un `<style>` sin nonce:
    //
    // - el `<style>` que sonner inyecta al importarse (no acepta nonce): ya no
    //   rompe nada, porque `toaster-sonner.tsx` importa `sonner/dist/styles.css`
    //   (medido: toast idéntico píxel a píxel), pero la violación sigue
    //   saliendo en cada carga;
    // - resueltos: el `<style>` de next-themes en lo prerenderizado (el layout
    //   público ya no pide `disableTransitionOnChange`) y el de
    //   `app/global-error.tsx` (su hoja es ahora `global-error.css`);
    // - atributos `style` propios renderizados en servidor: todos los que se
    //   vieron violar ya van en clases (la tabla de /detalle, la rejilla de
    //   KPI, el rail, el logo, los esqueletos y la ficha); vigila el resto el
    //   ratchet;
    // - atributos `style` de Radix (Select, Tabs) y de `next/image`, constantes
    //   de la librería: no rompen nada visible, pero violarían en cada carga.
    //
    // El detalle por ruta y lo que vigila el resto está en
    // `scripts/check_inline_styles.py`.
    //
    // El riesgo residual sigue acotado por `script-src`, que sí es estricto:
    // `'unsafe-inline'` en estilos no ejecuta código.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https://lh3.googleusercontent.com",
    "font-src 'self' data:",
    `connect-src 'self'${liveDev}`,
    "frame-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "report-uri /api/v1/security/csp-report",
  ].join("; ");
}

function withSecurityHeaders(response: NextResponse, csp: string) {
  response.headers.set("Content-Security-Policy", csp);
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  response.headers.set("Permissions-Policy", "camera=(), microphone=(), geolocation=()");
  return response;
}

/**
 * Deja pasar la request, o la reescribe a `destino` si se da. Con nonce hay que
 * reenviarlo en las cabeceras de la **request**: Next lo lee de ahí (no sólo
 * de la respuesta) para auto-estampar sus propios scripts inline de hidratación
 * y RSC. Sin ese reenvío, ninguno llevaría nonce y `strict-dynamic` los
 * bloquearía todos — página en blanco, porque React nunca hidrata.
 *
 * En la rama sin nonce se devuelve un `next()` (o un `rewrite()`) pelado: tocar
 * las cabeceras de la request no aporta nada y el HTML ya viene horneado del
 * build.
 */
function continuar(request: NextRequest, nonce: string | null, csp: string, destino?: URL) {
  if (!nonce) return destino ? NextResponse.rewrite(destino) : NextResponse.next();
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);
  const init = { request: { headers: requestHeaders } };
  return destino ? NextResponse.rewrite(destino, init) : NextResponse.next(init);
}

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const nonce = esPaginaPrerenderizada(pathname) ? null : btoa(crypto.randomUUID());
  const csp = buildCsp(nonce);

  // Las páginas internas de paginación sólo se alcanzan por el rewrite de más
  // abajo, que no vuelve a pasar por aquí. Lo que llega con su prefijo es un
  // acceso directo, y servirlo publicaría cada página de un hub bajo una segunda
  // URL: no existe, con sesión o sin ella (ver `lib/paginacion-hubs.ts`).
  if (esRutaPaginacionInterna(pathname)) {
    return withSecurityHeaders(new NextResponse(null, { status: 404 }), csp);
  }

  // La portada pasó de ser un `redirect("/resumen")` a servir la landing
  // pública, que es la única página que un buscador puede indexar. Quien ya
  // tiene sesión no debe aterrizar en el marketing: se le manda a su dashboard,
  // exactamente donde aterrizaba antes del cambio.
  if (pathname === "/" && request.cookies.get("session")) {
    return withSecurityHeaders(NextResponse.redirect(new URL("/resumen", request.url)), csp);
  }

  if (esRutaPublica(pathname)) {
    // `?p=N` de un hub se sirve desde un segmento interno para que cada página
    // tenga su entrada en la caché ISR. Es un rewrite, no un redirect: la URL
    // del navegador —la indexada— no cambia.
    const destino = destinoPaginaInterna(pathname, request.nextUrl.searchParams);
    return withSecurityHeaders(
      continuar(request, nonce, csp, destino ? new URL(destino, request.url) : undefined),
      csp,
    );
  }

  if (!request.cookies.get("session")) {
    const loginUrl = new URL("/login", request.url);
    // `pathname` + `search`, no sólo el path: el ámbito de una pantalla vive en
    // la query (`/mercado?tecnologia=SAP`), así que mandar sólo `/mercado`
    // devolvía al usuario una pantalla distinta de la que había pedido. El
    // destino se sanea al consumirlo (`lib/safe-redirect.ts`), que ya conserva
    // `search` — era este extremo el que nunca la enviaba.
    loginUrl.searchParams.set("redirect", `${pathname}${request.nextUrl.search}`);
    return withSecurityHeaders(NextResponse.redirect(loginUrl), csp);
  }

  return withSecurityHeaders(continuar(request, nonce, csp), csp);
}

// `monitoring` es el túnel de Sentry (`RUTA_TUNEL_SENTRY`): un POST que Next
// reescribe al ingest. Si entrara aquí, el guard de sesión respondería con un
// 307 a `/login` a cada reporte de un visitante anónimo, y a los demás les
// reenviaría el nonce y la CSP a un tercero. Va escrito a mano porque Next
// exige que el matcher sea un literal; el test del matcher lo ata a la
// constante.
export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|monitoring).*)"],
};
