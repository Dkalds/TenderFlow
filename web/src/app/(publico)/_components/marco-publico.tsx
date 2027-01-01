import Link from "next/link";
import { OutveyLogo } from "@/components/layout/outvey-logo";
import { CONTACT_EMAIL, solicitarAccesoHref } from "@/lib/contacto";
import { CONTENIDO } from "../_content/landing";
import { EnlaceSolicitarAcceso } from "./enlace-solicitar-acceso";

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

/**
 * Cabecera, `main` y pie de la superficie pública. Los montan los dos layouts:
 * el de lo prerenderizado (`(publico)`) y el de lo dinámico (`(publico-dinamico)`).
 *
 * La cabecera y el pie son el mismo marco pino que el rail de la consola, con
 * `dark` fijo para que sus controles tomen las tintas de fondo oscuro. La
 * cabecera es sticky; por eso los anclajes de la landing llevan `scroll-mt-*`, o
 * taparía el título al que se salta.
 */
export function MarcoPublico({ children }: { children: React.ReactNode }) {
  return (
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
            aria-label="Outvey Sector público · inicio"
            className="focus-visible:ring-ring rounded-sm focus-visible:ring-2 focus-visible:outline-none"
          >
            <OutveyLogo boxSize={30} sobreMarco showText={false} className="sm:hidden" />
            <OutveyLogo boxSize={30} sobreMarco className="hidden sm:flex" />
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
              superficie— /login no es una acción, es un muro: sin el acceso
              concedido no se puede ni crear la cuenta ni entrar con Google.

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
              <OutveyLogo boxSize={30} sobreMarco />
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
  );
}
