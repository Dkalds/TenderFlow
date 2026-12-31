import type { NextConfig } from "next";
import bundleAnalyzer from "@next/bundle-analyzer";
import { withSentryConfig } from "@sentry/nextjs/config";
import {
  legacyRedirects,
  redirectsDeEspaciosAbsorbidos,
  SUBRUTAS_MOVIDAS,
  VISTAS_MUDADAS,
} from "./src/lib/space-views";
// Ruta relativa y no alias `@/`: los `paths` de tsconfig no se aplican al
// cargar este fichero, igual que con `space-views` de arriba.
import { esNifValido, esValorLegalPlaceholder } from "./src/lib/legal-placeholder";
import { RUTA_TUNEL_SENTRY } from "./src/lib/sentry-opciones";

/**
 * Aquí viven solo las cabeceras de seguridad **estáticas**, las que no dependen
 * de la request: nosniff, X-Frame-Options, Referrer-Policy, Permissions-Policy,
 * X-DNS-Prefetch-Control y HSTS.
 *
 * El Content-Security-Policy NO se emite en este fichero. Se construye por
 * request en `src/proxy.ts` y va en enforcing (cabecera
 * `Content-Security-Policy`, no Report-Only), porque `script-src` usa un nonce
 * nuevo en cada respuesta junto a `'strict-dynamic'`: un array de headers
 * estático no puede generar ese valor. El matcher del proxy excluye
 * `/api`, `/_next/static`, `/_next/image`, `favicon.ico` y el túnel de Sentry
 * (`/monitoring`). En `/_next/static`
 * y `/_next/image` eso deja las de abajo como únicas cabeceras. `/api/*` no:
 * `rewrites()` lo proxya al backend FastAPI, que ya emite las suyas desde
 * `api/middleware.py::SecurityHeadersMiddleware` —incluido un CSP propio
 * (`default-src 'none'`) pensado para respuestas JSON—, así que ahí conviven
 * las dos fuentes.
 *
 * `style-src` va sin `'unsafe-inline'` en producción: nonce donde la página lo
 * lleva y solo `'self'` en lo prerenderizado (lo medido, en el comentario C2.8
 * de `src/proxy.ts`). El relajamiento que queda es `script-src 'unsafe-inline'`
 * en lo prerenderizado, que no puede llevar nonce. (`'unsafe-eval'` y
 * `style-src 'unsafe-inline'` aparecen solo en desarrollo; `img-src` y `font-src`
 * admiten además `data:`, y `img-src` el CDN de avatares de Google.)
 */
const nextConfig: NextConfig = {
  /**
   * Security headers applied to all routes.
   */
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          {
            key: "Referrer-Policy",
            value: "strict-origin-when-cross-origin",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
          { key: "X-DNS-Prefetch-Control", value: "off" },
          {
            key: "Strict-Transport-Security",
            value: "max-age=63072000; includeSubDomains; preload",
          },
        ],
      },
    ];
  },

  /**
   * Redirects de las rutas que un espacio del rediseño ha absorbido.
   *
   * La tabla vive en `src/lib/space-views.ts` y sólo emite el redirect cuando
   * el espacio destino existe de verdad, así que la migración por lotes nunca
   * deja una URL apuntando a un 404. Son permanentes (308): la ruta antigua no
   * va a volver, y así los marcadores y los buscadores se actualizan solos.
   * Next arrastra la query entrante, de modo que un enlace con filtros llega
   * al espacio con su ámbito intacto.
   *
   * Detrás van las subrutas que cambiaron de espacio con su parámetro
   * (`SUBRUTAS_MOVIDAS`, hoy la ficha de empresa), con la misma regla.
   *
   * Delante, los `?vista=` de un espacio retirado por entero (hoy Empresas,
   * que vive en Competencia): Next aplica el primer redirect que casa, y en la
   * fusión de queries gana la del destino, así que el genérico mandaría
   * `/empresas?vista=revision` al maestro. Y las vistas que cambiaron de
   * espacio (`VISTAS_MUDADAS`, hoy Renovaciones), también por su `?vista=`.
   */
  async redirects() {
    return [...redirectsDeEspaciosAbsorbidos(), ...VISTAS_MUDADAS, ...legacyRedirects(), ...SUBRUTAS_MOVIDAS].map(
      (redirect) => ({ ...redirect, permanent: true }),
    );
  },

  /**
   * Proxy de `/api/*` al backend FastAPI.
   *
   * Este rewrite no puede añadir cabeceras a la petición. La del secreto de
   * origen (`x-tf-origin-secret`, que le dice a la API que la IP de `x-real-ip`
   * es la del visitante; RFC 2026-10-24, opción B) la pone una ruta de
   * `web/vercel.json` con `continue: true` antes de que llegue aquí, con el
   * valor de la variable de servidor `API_ORIGIN_SECRET`.
   *
   * Los rewrites se hornean en el build, así que el valor que tenga
   * `API_BASE_URL` en ese momento es el que queda grabado en el despliegue.
   * Frontend (Vercel) y API (Render) están en orígenes distintos, de modo que
   * un build de Vercel sin la variable dejaba TODA la app apuntando a
   * `http://localhost:8080` — con el build en verde y fallos de red solo en
   * runtime. Se falla el build en su lugar.
   *
   * El guard mira `VERCEL_ENV === "production"`, no `VERCEL` ni `NODE_ENV`:
   *
   * - `NODE_ENV` es "production" en cualquier `next build`, incluido el del job
   *   `frontend` de CI, que compila sin API_BASE_URL a propósito (comprueba que
   *   compila, no despliega) y para el que el fallback local es correcto.
   * - `VERCEL` está a 1 también en los previews, y el proyecto **no** tiene la
   *   variable definida en ese entorno: cortar ahí rompía todos los previews
   *   sin proteger nada que no estuviera ya roto (un preview siempre horneó
   *   el fallback local; ver backlog).
   *
   * Queda acotado al único despliegue donde la variable existe y donde su
   * ausencia sí es un incidente: producción.
   */
  async rewrites() {
    const esProduccionVercel = process.env.VERCEL_ENV === "production";
    if (esProduccionVercel && !process.env.API_BASE_URL) {
      throw new Error(
        "API_BASE_URL no está definida en el proyecto de Vercel. Los rewrites de " +
          "/api/* se resuelven en build time: sin ella el despliegue apuntaría a " +
          "http://localhost:8080 y la app fallaría en runtime.",
      );
    }
    // Identificación del responsable del tratamiento y canal de ejercicio de
    // derechos. En producción no son opcionales: el sitio es indexable y recoge
    // una dirección de correo por consentimiento explícito, así que el RGPD
    // (art. 13) y la LSSI-CE (art. 10) exigen publicarlos en el momento de la
    // recogida. Antes su ausencia solo hacía desaparecer el bloque de la página
    // —el fallo más silencioso posible para una obligación legal—, así que
    // rompe el build de producción (hoy solo avisa: ver el `shortcut:` siguiente).
    //
    // shortcut: avisa en vez de romper el build (decisión del propietario,
    // 2026-12-05) mientras los datos societarios reales no están en Vercel; en
    // cuanto lo estén, volver al throw para que no se pueda desplegar sin ellos.
    //
    // "Definida" no basta, y esto no es hipotético: la comprobación anterior era
    // `!valor?.trim()`, así que las variables del proyecto de Vercel pasaron el
    // guard llevando dentro el recordatorio de que había que cambiarlas, y
    // /aviso-legal publicó «Responsable: PLACEHOLDER LOCAL - NO DESPLEGAR, con
    // NIF X0000000X». Un valor de relleno se rechaza igual que uno vacío; el
    // criterio vive en `src/lib/legal-placeholder.ts`, que `lib/legal.ts` usa
    // también en render para que la página nunca imprima uno.
    if (esProduccionVercel) {
      const legales = {
        NEXT_PUBLIC_LEGAL_RESPONSABLE: process.env.NEXT_PUBLIC_LEGAL_RESPONSABLE,
        NEXT_PUBLIC_LEGAL_NIF: process.env.NEXT_PUBLIC_LEGAL_NIF,
        NEXT_PUBLIC_LEGAL_DOMICILIO: process.env.NEXT_PUBLIC_LEGAL_DOMICILIO,
        NEXT_PUBLIC_CONTACT_EMAIL: process.env.NEXT_PUBLIC_CONTACT_EMAIL,
      };
      const invalidas = Object.entries(legales)
        .filter(
          ([nombre, valor]) =>
            esValorLegalPlaceholder(valor) || (nombre === "NEXT_PUBLIC_LEGAL_NIF" && !esNifValido(valor)),
        )
        .map(([nombre, valor]) => (valor?.trim() ? `${nombre} (valor de relleno o no válido)` : nombre));
      if (invalidas.length > 0) {
        console.warn(
          `[next.config] Variables del aviso legal sin un valor real en el proyecto de Vercel: ${invalidas.join(", ")}. ` +
            "Sin ellas /aviso-legal se publica sin identificar al responsable del " +
            "tratamiento ni ofrecer canal para ejercer derechos.",
        );
      }
    }
    if (process.env.VERCEL_ENV === "preview" && !process.env.API_BASE_URL) {
      // No aborta el build —el preview es útil para revisar UI— pero deja
      // constancia de por qué sus llamadas a /api/* no van a resolver.
      console.warn(
        "[next.config] Preview sin API_BASE_URL: /api/* queda apuntando a " +
          "http://localhost:8080 y las llamadas al backend fallarán en runtime.",
      );
    }
    const apiBase = process.env.API_BASE_URL ?? "http://localhost:8080";
    return [
      {
        source: "/api/:path*",
        destination: `${apiBase}/api/:path*`,
      },
    ];
  },

  /**
   * Caché del router en el cliente para las rutas dinámicas.
   *
   * Todo el dashboard es `force-dynamic` (`app/(dashboard)/layout.tsx`), y desde
   * Next 15 el cliente no guarda el RSC de una ruta dinámica
   * (`staleTimes.dynamic` vale 0): volver a una pantalla recién vista era otra
   * petición a la función de Vercel, con el `loading.tsx` parpadeando mientras
   * llegaba. Con 30 s, el router reutiliza durante ese tiempo el RSC de una ruta
   * dinámica ya visitada.
   *
   * Lo que se reutiliza es el árbol de Server Components —layouts, metadatos y
   * el estado deshidratado del prefetch en servidor—, no los datos de la
   * pantalla: esos los gobierna React Query, con su `staleTime` y sus refetch, y
   * `HydrationBoundary` nunca pisa una consulta de la caché del navegador con un
   * estado deshidratado más viejo que ella. Atrás/adelante no cambia: ya se
   * servía de la caché.
   *
   * No cruza sesiones. La caché vive en la memoria de la pestaña, y entrar y
   * salir de la sesión son navegaciones completas, no del router:
   * `window.location.href` en `app/login/_hooks/use-login-form.ts`, en el menú
   * de cuenta (`components/layout/console-rail.tsx`), al borrar la cuenta y en
   * `lib/api-client.ts` ante un 401. Recargar el documento la destruye, así que
   * nadie navega sobre el RSC de la sesión anterior.
   */
  experimental: {
    staleTimes: {
      dynamic: 30,
    },
  },

  /** Allow external images (e.g., Google avatar) */
  images: {
    remotePatterns: [
      {
        protocol: "https",
        hostname: "lh3.googleusercontent.com",
      },
    ],
  },

  /**
   * Recorta del SDK de Sentry lo que no se usa: las trazas de navegación y sus
   * mensajes de depuración. El SDK los deja detrás de estas dos constantes y,
   * con Turbopack, `withSentryConfig` no las define por su cuenta. Medido el
   * 2026-10-10: el SDK del navegador baja de 163 KB a 90 KB sin comprimir. Va
   * en un chunk aparte (`src/instrumentation-client.ts`), pero lo descarga
   * cada visitante.
   */
  compiler: {
    define: {
      __SENTRY_DEBUG__: false,
      __SENTRY_TRACING__: false,
    },
  },

  /**
   * El commit de este build, para que Ops lo compare con el último integrado. Solo
   * entra en el código que lo lee (`tareas-card`). Vacío fuera de Vercel.
   */
  env: {
    NEXT_PUBLIC_COMMIT: process.env.VERCEL_GIT_COMMIT_SHA?.slice(0, 7) ?? "",
  },

  /** Strict React mode for development */
  reactStrictMode: true,

  /** Hide X-Powered-By header */
  poweredByHeader: false,

  /** Output standalone for Docker deployment (skip on Vercel) */
  ...(process.env.VERCEL ? {} : { output: "standalone" as const }),
};

/**
 * Analizador de bundle (C7.6).
 *
 * Detrás de `ANALYZE=true` para que un `npm run build` normal no pague la
 * generación de los informes. El **gate** de CI no es este plugin sino
 * `scripts/check_bundle_budget.py`, que lee el First Load JS por ruta de
 * `.next/diagnostics/route-bundle-stats.json` y lo compara con
 * `bundle-budget.json`: un techo que solo puede bajar, y un objetivo por ruta.
 *
 * Con Turbopack este plugin no escribe nada (lo avisa al arrancar: es de
 * webpack). Para *entender* una regresión —qué módulo engordó la ruta— la
 * herramienta es `npx next analyze --output` y su `export --route`; así se
 * midió el desglose del 2026-10-25 (ver `scripts/check_bundle_budget.py`).
 */
const withBundleAnalyzer = bundleAnalyzer({
  enabled: process.env.ANALYZE === "true",
  openAnalyzer: false,
});

/**
 * Sentry (errores del navegador y del servidor de Next).
 *
 * - `org` y `project` son los del proyecto que creó la integración de Sentry
 *   del Marketplace de Vercel. No son secretos; el token sí, y llega por
 *   `SENTRY_AUTH_TOKEN`.
 * - `tunnelRoute`: los eventos del navegador van a una ruta propia que Next
 *   reescribe al ingest de Sentry. Deja la CSP en `connect-src 'self'` y
 *   esquiva a los bloqueadores. El matcher de `src/proxy.ts` la excluye: sin
 *   eso el guard de sesión devolvería un 307 a `/login` a cada reporte de un
 *   visitante anónimo.
 * - `sourcemaps.disable` sin token: con Turbopack el plugin enciende
 *   `productionBrowserSourceMaps` para subirlos y borrarlos después. Un build
 *   sin token —el job `frontend`, el E2E, la imagen de Docker— no podría
 *   subirlos, así que tampoco los genera.
 * - `routeManifestInjection: false` y sin aviso de `onRouterTransitionStart`:
 *   las dos cosas sirven a las trazas de navegación, que están apagadas
 *   (`src/lib/sentry-opciones.ts`).
 * - `telemetry: false`: el plugin no informa a Sentry de cada build.
 */
export default withSentryConfig(withBundleAnalyzer(nextConfig), {
  org: "tenderflow",
  project: "sentry-bole-coin",
  silent: !process.env.CI,
  tunnelRoute: RUTA_TUNEL_SENTRY,
  sourcemaps: { disable: !process.env.SENTRY_AUTH_TOKEN },
  routeManifestInjection: false,
  suppressOnRouterTransitionStartWarning: true,
  telemetry: false,
});
