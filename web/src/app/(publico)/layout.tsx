import type { Metadata } from "next";
import Link from "next/link";
import { ThemeProvider } from "next-themes";
import { TenderFlowLogo } from "@/components/layout/tenderflow-logo";
import { CONTACT_EMAIL, solicitarAccesoHref } from "@/lib/contacto";
import { CONTENIDO } from "./_content/landing";
import { EnlaceSolicitarAcceso } from "./_components/enlace-solicitar-acceso";

/**
 * Layout de la superficie pública.
 *
 * Su única responsabilidad de SEO es **revertir el `noindex` heredado**:
 * `app/layout.tsx` marca toda la aplicación como no indexable porque
 * TenderFlow nació siendo un dashboard privado entero, y ese sigue siendo el
 * default correcto. Lo que se indexa es la excepción, y la excepción se declara
 * aquí, en el grupo de rutas que de verdad es público.
 *
 * No monta `ConsoleFrame` ni la paleta de comandos ni el asistente: son piezas
 * cliente que exigen sesión. Todo el **contenido** que cuelga de este layout se
 * renderiza en servidor, que es lo que un rastreador puede leer; las dos islas
 * cliente que hay —`ThemeProvider` y el ancla con evento del CTA— no aportan
 * texto que dependa de la hidratación. La cabecera y el pie son el mismo marco
 * pino que el rail de la consola, con `dark` fijo para que sus controles tomen
 * las tintas de fondo oscuro. La cabecera es sticky; por eso los anclajes de la
 * landing llevan `scroll-mt-*`, o taparía el título al que se salta.
 *
 * Los providers de la aplicación (react-query, sesión, tooltips, nuqs) no se
 * montan aquí: viven en los grupos que los usan, porque en esta superficie sólo
 * servían para engordar el bundle de una página de marketing y disparar un
 * `GET /auth/me` por visita anónima. Lo que sí monta son dos islas mínimas.
 * `EnlaceSolicitarAcceso` es la del CTA del header, y existe por lo mismo que
 * en la landing: sin su evento, el botón más persistente del sitio sería un
 * punto ciego en la medición; su ancla y su `href` llegan renderizados desde el
 * servidor, así que sin JavaScript el enlace funciona igual. El tema sí hace
 * falta: el variant `dark` del proyecto es class-driven
 * (`@custom-variant dark` en `globals.css`), así que sin la clase `.dark` un
 * visitante con el sistema en oscuro vería la landing en claro. Va **sin**
 * `nonce` a propósito — estas rutas se prerenderizan y su CSP no lo lleva
 * (ver `src/proxy.ts`). Y por lo mismo sin `disableTransitionOnChange`: con
 * él, next-themes inyecta al montar un `<style>` que corta las transiciones, y
 * sin nonce una CSP sin `'unsafe-inline'` lo bloquearía en cada visita (C2.8).
 * Aquí no hay selector de tema; solo se nota si el visitante cambia el del
 * sistema con la página abierta, y entonces los colores transicionan.
 */
export const metadata: Metadata = {
  robots: { index: true, follow: true },
};

/* Enlace de la cabecera. `py-2` da una diana de 36 px; `whitespace-nowrap`, que
 * «Iniciar sesión» no parta en dos renglones a 320 px. */
const ENLACE_CABECERA =
  "text-rail-muted hover:text-rail-foreground focus-visible:ring-ring rounded-sm py-2 text-sm font-medium " +
  "whitespace-nowrap transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none";

/* Enlace del pie: `py-2` da una diana de más de 32 px sin solapar la fila de al lado. */
const ENLACE_PIE =
  "hover:text-rail-foreground focus-visible:ring-ring inline-flex items-center rounded-sm px-1 " +
  "py-2 transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none";

/* Orden deliberado: primero la superficie de datos que se puede ver sin cuenta,
 * después las tres páginas que responden a «de dónde sale esto» y sólo al final
 * lo legal. */
const ENLACES_PIE = [
  { href: "/licitaciones", texto: "Licitaciones" },
  { href: "/cpv", texto: "Por CPV" },
  { href: "/cobertura", texto: "Cobertura" },
  { href: "/metodologia", texto: "Metodología" },
  { href: "/seguridad", texto: "Seguridad" },
  { href: "/aviso-legal", texto: "Aviso legal" },
];

export default function PublicoLayout({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system">
      <div className="bg-background flex min-h-dvh flex-col">
        <header className="dark bg-rail text-rail-foreground border-rail-line sticky top-0 z-40 border-b">
          {/* Una sola fila a cualquier ancho y una sola nav en el DOM. En móvil
              se queda el símbolo sin el nombre y el CTA pasa al cuerpo, que lo
              lleva en el hero, en los hubs y en los índices (`CierrePublico`):
              con las tres filas de antes, la cabecera se comía un quinto de la
              pantalla. Los enlaces no se esconden: son la vía de los hubs. */}
          <div className="mx-auto flex h-14 w-full max-w-6xl items-center gap-x-3 px-4 min-[360px]:px-6 sm:h-16 sm:gap-x-7">
            <Link
              href="/"
              aria-label="TenderFlow — inicio"
              className="focus-visible:ring-ring rounded-sm focus-visible:ring-2 focus-visible:outline-none"
            >
              <TenderFlowLogo boxSize={30} sobreMarco showText={false} className="sm:hidden" />
              <TenderFlowLogo boxSize={30} sobreMarco className="hidden sm:flex" />
            </Link>
            {/* Estos dos enlaces son la vía por la que la superficie de datos
              recibe autoridad interna. Sin ellos los hubs solo existen en el
              sitemap: rastreables, pero sin nada que los respalde. */}
            <nav aria-label="Secciones" className="mr-auto flex items-center gap-x-3 sm:gap-x-6">
              <Link href="/licitaciones" className={ENLACE_CABECERA}>
                Licitaciones
              </Link>
              <Link href="/cpv" className={ENLACE_CABECERA}>
                Por CPV
              </Link>
            </nav>
            {/* El header llevaba "Iniciar sesión" como único botón, y era el
              CTA más persistente del sitio: acompaña al visitante durante toda
              la página. Para quien llega sin cuenta —el público entero de esta
              superficie— /login no es una acción, es un muro: el alta responde
              403 y el login con Google es fail-closed sin allowlist. La propia
              FAQ lo dice ("por eso el botón principal es solicitar acceso y no
              crear una cuenta") mientras el header decía lo contrario.

              Ahora la jerarquía coincide con el producto: solicitar acceso es
              el botón, y acceder es un enlace para quien ya tiene cuenta y sabe
              lo que busca.

              utm_content distingue en Vercel Analytics desde qué CTA se llega a
              /login; el canonical de /login colapsa las variantes. */}
            <div className="flex items-center gap-5">
              <Link href="/login?utm_source=publico&utm_content=header" className={ENLACE_CABECERA}>
                Iniciar sesión
              </Link>
              <EnlaceSolicitarAcceso
                href={solicitarAccesoHref()}
                ubicacion="header"
                className="bg-primary text-primary-foreground hover:bg-primary-solid-hover focus-visible:ring-ring focus-visible:ring-offset-background hidden h-9 items-center justify-center rounded-md px-4 text-sm font-semibold whitespace-nowrap transition-[scale,background-color] duration-150 ease-out focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none active:scale-[0.97] sm:inline-flex"
              >
                {CONTENIDO.ctaPrimario}
              </EnlaceSolicitarAcceso>
            </div>
          </div>
        </header>

        {/* Destino del skip link. Sin `tabIndex={-1}` el salto mueve el scroll
            pero no el foco en Safari, así que el teclado seguía atrapado en la
            cabecera después de "saltar al contenido" — mismo motivo por el que
            lo llevan los otros dos `main` de la app (/login y el dashboard). */}
        <main id="main-content" tabIndex={-1} className="flex-1">
          {children}
        </main>

        <footer className="dark bg-rail text-rail-foreground border-rail-line border-t">
          <div className="mx-auto w-full max-w-6xl px-6 py-12">
            <div className="flex flex-wrap items-start justify-between gap-x-14 gap-y-8">
              <div className="max-w-[38ch]">
                <TenderFlowLogo boxSize={30} sobreMarco />
                <p className="text-rail-muted text-tf-body mt-4 leading-relaxed">
                  Inteligencia de licitaciones públicas de tecnología enterprise en España, sobre fuentes oficiales.
                </p>
              </div>
              {/* Las tres páginas de evidencia —cobertura, metodología y
                seguridad— entran aquí porque hasta ahora no las enlazaba nadie:
                estaban publicadas y sólo se llegaba a ellas escribiendo la URL,
                cosa que no hace ningún visitante. Son además lo que pregunta
                quien evalúa el producto, así que el pie es el sitio donde se
                buscan. */}
              <nav
                aria-label="Enlaces del pie"
                className="text-rail-muted text-tf-body -mx-1 grid grid-cols-2 gap-x-10 font-medium sm:grid-cols-3"
              >
                {ENLACES_PIE.map((enlace) => (
                  <Link key={enlace.href} href={enlace.href} className={ENLACE_PIE}>
                    {enlace.texto}
                  </Link>
                ))}
                {CONTACT_EMAIL && (
                  <a href={`mailto:${CONTACT_EMAIL}`} className={ENLACE_PIE}>
                    Contacto
                  </a>
                )}
                <Link href="/login?utm_source=publico&utm_content=footer" className={ENLACE_PIE}>
                  Acceder
                </Link>
              </nav>
            </div>
          </div>
        </footer>
      </div>
    </ThemeProvider>
  );
}
