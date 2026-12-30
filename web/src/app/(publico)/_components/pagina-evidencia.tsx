import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { ANCLA_SOLICITUD } from "@/lib/contacto";
import { slugificar } from "@/lib/slug";
import { cn } from "@/lib/utils";
import { CONTENIDO } from "../_content/landing";
import { BandaPagina, EntradaBanda } from "./banda-pagina";
import { CTA_PRIMARIO, TITULO_SECCION } from "./piel-publica";

export interface SeccionEvidencia {
  titulo: string;
  texto: string[];
  puntos?: string[];
  /** El dibujo de lo que dice la prosa, tras ella y antes de los puntos. */
  figura?: ReactNode;
}

/**
 * Plantilla de las tres páginas de evidencia: /cobertura, /metodologia y
 * /seguridad. Son textos largos que se consultan por partes, así que desde `lg`
 * el índice de secciones acompaña a la lectura; en móvil, donde ocuparía una
 * pantalla antes del texto, no está.
 *
 * `children` va tras las secciones y antes del cierre: es donde /cobertura pone
 * el inventario que lee de la API.
 */
export function PaginaEvidencia({
  titulo,
  introduccion,
  secciones,
  masSecciones = [],
  children,
}: {
  titulo: string;
  introduccion: string;
  secciones: SeccionEvidencia[];
  /** Titulares de las secciones que van en `children`, para el índice; su `id` es el titular en slug. */
  masSecciones?: readonly string[];
  children?: ReactNode;
}) {
  return (
    <article>
      <BandaPagina
        conHoja={false}
        titulo={titulo}
        antes={
          <Link
            href="/"
            className="text-muted-foreground hover:text-foreground focus-visible:ring-ring mb-8 inline-flex min-h-8 items-center gap-2 rounded-sm text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            Volver a TenderFlow
          </Link>
        }
      >
        <EntradaBanda>{introduccion}</EntradaBanda>
      </BandaPagina>

      <div className="mx-auto w-full max-w-6xl px-6 pb-16">
        <div className="gap-x-16 lg:grid lg:grid-cols-[13rem_minmax(0,1fr)]">
          <nav aria-label="En esta página" className="hidden lg:block">
            <ul className="sticky top-24 mt-16 space-y-1">
              {[...secciones.map((seccion) => seccion.titulo), ...masSecciones].map((nombre) => (
                <li key={nombre}>
                  <a
                    href={`#${slugificar(nombre)}`}
                    className="text-muted-foreground hover:text-primary focus-visible:ring-ring block rounded-sm py-1.5 text-sm leading-snug transition-colors focus-visible:ring-2 focus-visible:outline-none"
                  >
                    {nombre}
                  </a>
                </li>
              ))}
            </ul>
          </nav>

          <div className="divide-divider divide-y">
            {secciones.map((seccion) => (
              <section key={seccion.titulo} id={slugificar(seccion.titulo)} className="scroll-mt-20 py-12 md:py-16">
                <h2 className={cn(TITULO_SECCION, "max-w-[28ch]")}>{seccion.titulo}</h2>
                {seccion.texto.map((parrafo) => (
                  <p key={parrafo} className="mt-5 max-w-[66ch] text-base leading-relaxed text-pretty md:text-lg">
                    {parrafo}
                  </p>
                ))}
                {seccion.figura && <div className="mt-10">{seccion.figura}</div>}
                {seccion.puntos ? (
                  <ul className="divide-divider-subtle mt-8 max-w-[72ch] divide-y">
                    {seccion.puntos.map((punto) => (
                      <li key={punto} className="text-muted-foreground py-3 text-base leading-relaxed">
                        {punto}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </section>
            ))}
          </div>
        </div>

        {children}

        <footer className="dark bg-rail text-foreground rounded-xl p-7 sm:flex sm:items-center sm:justify-between sm:gap-10 sm:p-10">
          <p className={cn(TITULO_SECCION, "max-w-[34ch]")}>Contrasta estas reglas con tus propios expedientes.</p>
          {/* La misma etiqueta que los demás CTA del sitio: hay un test que
              exige que todos los botones de acceso lleven al mismo formulario. */}
          <Link href={`/#${ANCLA_SOLICITUD}`} className={cn(CTA_PRIMARIO, "mt-6 shrink-0 sm:mt-0")}>
            {CONTENIDO.ctaPrimario}
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </footer>
      </div>
    </article>
  );
}
