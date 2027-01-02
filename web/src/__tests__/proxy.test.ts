import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { proxy, config } from "@/proxy";
import { RUTA_TUNEL_SENTRY } from "@/lib/sentry-opciones";

/**
 * `proxy.ts` decide qué rutas se sirven sin sesión, a dónde va quien no la
 * tiene y qué CSP recibe cada respuesta. El contrato se fija desde fuera, sobre
 * `proxy()` y no sobre sus constantes; que cada página del grupo `(publico)` se
 * sirva sin sesión lo recorre `rutas-publicas.test.ts`.
 */

function pedir(ruta: string, { conSesion = false } = {}): Response {
  const req = new NextRequest(new URL(`https://outvey.example${ruta}`));
  if (conSesion) req.cookies.set("session", "token-de-prueba");
  return proxy(req);
}

const destino = (res: Response) => res.headers.get("location");
const csp = (res: Response) => res.headers.get("content-security-policy") ?? "";

/** Ruta a la que el proxy reescribe la petición, o `null` si la deja pasar tal cual. */
function reescritura(res: Response): string | null {
  const url = res.headers.get("x-middleware-rewrite");
  return url ? new URL(url).pathname : null;
}

describe("sesión", () => {
  it.each([
    "/login",
    "/restablecer-contrasena",
    "/verificar-correo",
    "/baja-correo?k=clave&t=firma",
    "/robots.txt",
    "/sitemap.xml",
    "/sitemap/3.xml",
    "/sitemap-index.xml",
    "/opengraph-image",
    "/manifest.webmanifest",
    "/favicon.svg",
    "/icono-192.png",
    "/sw.js",
    // Telemetría de plataforma: sin ella se pierden las visitas anónimas.
    "/_vercel/insights/script.js",
    "/_vercel/insights/event",
    "/_vercel/speed-insights/vitals",
  ])("%s se sirve sin ella", (ruta) => {
    expect(destino(pedir(ruta))).toBeNull();
  });

  // Lo que no está declarado público, no lo es: también una ruta desconocida.
  it.each(["/resumen", "/radar", "/oportunidades", "/ops", "/mi-perfil", "/pantalla-que-aun-no-existe"])(
    "%s sin ella redirige a /login",
    (ruta) => {
      expect(new URL(destino(pedir(ruta))!).pathname).toBe("/login");
    },
  );

  it("conserva ruta y query en el parámetro de vuelta", () => {
    // El ámbito de una pantalla vive en la query.
    const location = destino(pedir("/mercado?tecnologia=SAP"))!;
    expect(new URL(location).searchParams.get("redirect")).toBe("/mercado?tecnologia=SAP");
  });

  it("con ella no redirige, salvo la portada, que manda al dashboard", () => {
    expect(destino(pedir("/resumen", { conSesion: true }))).toBeNull();
    expect(new URL(destino(pedir("/", { conSesion: true }))!).pathname).toBe("/resumen");
  });
});

describe("CSP", () => {
  // Un nonce es por petición y el HTML prerenderizado se horneó en el build (o
  // en la caché ISR, la página reescrita): con nonce quedaría en blanco.
  it.each(["/", "/aviso-legal", "/licitaciones", "/cpv/72000000", "/licitaciones/cataluna?p=3"])(
    "lo prerenderizado va sin nonce y con 'unsafe-inline' en script-src: %s",
    (ruta) => {
      const politica = csp(pedir(ruta));
      expect(politica).toMatch(/script-src [^;]*'unsafe-inline'/);
      expect(politica).not.toContain("nonce-");
      expect(politica).not.toContain("strict-dynamic");
    },
  );

  it.each(["/resumen", "/login", "/verificar-correo"])(
    "el dashboard y las pantallas de credenciales llevan strict-dynamic y un nonce nuevo por petición: %s",
    (ruta) => {
      const politica = csp(pedir(ruta, { conSesion: true }));
      expect(politica).toContain("nonce-");
      expect(politica).toContain("strict-dynamic");
      expect(csp(pedir(ruta, { conSesion: true }))).not.toBe(politica);
    },
  );

  it("en producción style-src no lleva 'unsafe-inline': nonce y sonner con sesión, solo 'self' en lo prerenderizado (C2.8)", () => {
    vi.stubEnv("NODE_ENV", "production");
    // La huella de lo que inyecta la versión instalada: si sonner cambia su hoja, hay que copiar la nueva a `proxy.ts`.
    const sonner = readFileSync("node_modules/sonner/dist/index.mjs", "utf8");
    const hoja: string = JSON.parse(/^__insertCSS\((".*")\);?$/m.exec(sonner)![1]);
    const huella = (texto: string) => `'sha256-${createHash("sha256").update(texto).digest("base64")}'`;

    const conNonce = csp(pedir("/resumen", { conSesion: true }));
    const nonce = /'nonce-([^']+)'/.exec(conNonce)?.[1];
    expect(nonce).toBeTruthy();
    expect(conNonce).toContain(`style-src 'self' 'nonce-${nonce}' ${huella(hoja)} ${huella("")};`);

    expect(csp(pedir("/"))).toContain("style-src 'self';");
  });

  it("el puerto del modo live de impeccable solo se abre fuera de producción", () => {
    const enDesarrollo = csp(pedir("/"));
    expect(enDesarrollo).toMatch(/script-src [^;]*http:\/\/localhost:8400/);
    expect(enDesarrollo).toMatch(/connect-src [^;]*http:\/\/localhost:8400/);

    vi.stubEnv("NODE_ENV", "production");
    expect(csp(pedir("/", { conSesion: true }))).not.toContain("localhost");
    expect(csp(pedir("/resumen", { conSesion: true }))).not.toContain("localhost");
  });

  it("cada respuesta lleva la política y las cabeceras de seguridad", () => {
    const res = pedir("/resumen");
    expect(csp(res)).toContain("frame-ancestors 'none'");
    // El service worker de los avisos push.
    expect(csp(res)).toContain("worker-src 'self'");
    expect(res.headers.get("x-content-type-options")).toBe("nosniff");
    expect(res.headers.get("referrer-policy")).toBe("strict-origin-when-cross-origin");
  });
});

describe("paginación de los hubs", () => {
  // `?p=N` es la URL indexada; el proxy la traduce a un segmento interno para
  // que la página no lea la query y siga en la caché ISR (`lib/paginacion-hubs.ts`).
  it.each([
    ["/licitaciones/cataluna?p=3", "/hub-paginado/licitaciones/cataluna/3"],
    ["/licitaciones/cataluna?p=03", "/hub-paginado/licitaciones/cataluna/3"],
    ["/licitaciones/cataluna?p=3&utm_source=boletin", "/hub-paginado/licitaciones/cataluna/3"],
    ["/licitaciones/organo/consejeria-de-sanidad?p=2", "/hub-paginado/licitaciones/organo/consejeria-de-sanidad/2"],
    ["/cpv/72000000?p=12", "/hub-paginado/cpv/72000000/12"],
  ])("%s se sirve desde la página interna, con o sin sesión", (ruta, interna) => {
    const res = pedir(ruta);
    // La URL entera: el rewrite no arrastra la query, que entraría en la clave de caché.
    expect(res.headers.get("x-middleware-rewrite")).toBe(`https://outvey.example${interna}`);
    // Rewrite y no redirect: la URL del navegador, la indexada, no cambia.
    expect(destino(res)).toBeNull();
    expect(res.status).toBe(200);
    expect(reescritura(pedir(ruta, { conSesion: true }))).toBe(interna);
  });

  it.each([
    // Es la página 1 del hub…
    ...["", "?p=1", "?p=0", "?p=-2", "?p=abc", "?p=2.5", "?p=", "?p=3&p=4", "?q=3"].map(
      (query) => `/licitaciones/cataluna${query}`,
    ),
    // …o una ruta que no pagina.
    "/licitaciones?p=2",
    "/licitaciones/organo?p=2",
    "/cpv?p=2",
    "/licitaciones/cataluna/obras-de-x/EXP-1?p=2",
    "/aviso-legal?p=2",
  ])("%s se sirve tal cual", (ruta) => {
    const res = pedir(ruta);
    expect(reescritura(res)).toBeNull();
    expect(destino(res)).toBeNull();
    expect(res.headers.get("x-middleware-next")).toBe("1");
  });

  it("una ruta privada con ?p= sigue exigiendo sesión", () => {
    const res = pedir("/resumen?p=2");
    expect(reescritura(res)).toBeNull();
    expect(new URL(destino(res)!).pathname).toBe("/login");
  });

  it.each([
    "/hub-paginado/licitaciones/cataluna/3",
    "/hub-paginado/licitaciones/organo/consejeria-de-sanidad/2",
    "/hub-paginado/cpv/72000000/2",
    "/hub-paginado",
    // Next casa también la forma decodificada: la denegación tiene que cubrirla.
    "/hub%2Dpaginado/licitaciones/cataluna/3",
    "/HUB-PAGINADO/cpv/72000000/2",
    // Con `?p=` no se reescribe dos veces.
    "/hub-paginado/licitaciones/cataluna/3?p=4",
  ])("el árbol interno no es una URL pública: %s da 404, con o sin sesión", (ruta) => {
    const res = pedir(ruta);
    expect(res.status).toBe(404);
    expect(reescritura(res)).toBeNull();
    expect(destino(res)).toBeNull();
    expect(csp(res)).toContain("frame-ancestors 'none'");
    expect(res.headers.get("x-content-type-options")).toBe("nosniff");
    expect(pedir(ruta, { conSesion: true }).status).toBe(404);
  });
});

describe("el matcher", () => {
  it("excluye la API, los estáticos de Next y el túnel de Sentry, y nada más", () => {
    // Si dejara de cubrir el resto, el guard de sesión no correría y ningún
    // test de arriba lo vería.
    expect(config.matcher).toEqual(["/((?!api|_next/static|_next/image|favicon.ico|monitoring).*)"]);
  });

  it("el túnel excluido es el que se le da a Sentry", () => {
    // El matcher es un literal (Next lo exige): si diverge de la constante, los
    // reportes sin sesión acaban en un 307 a /login.
    const matcher = new RegExp(`^${config.matcher[0]}$`);
    expect(matcher.test(RUTA_TUNEL_SENTRY)).toBe(false);
    expect(matcher.test("/resumen")).toBe(true);
  });
});
