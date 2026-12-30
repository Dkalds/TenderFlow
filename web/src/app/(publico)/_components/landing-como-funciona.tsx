import { CONTENIDO } from "../_content/landing";
import { CapturaProducto } from "./landing-captura";
import { ANCHO, H2_LANDING } from "./landing-piel";
import { MarcoCaptura } from "./marco-captura";

/**
 * Cómo funciona: las tres decisiones, a renglón completo y con su nombre en
 * grande. Son la promesa del titular del hero, así que se leen de un barrido
 * antes de entrar en el párrafo de cada una.
 *
 * El `id` es el destino del CTA secundario del hero, así que no se renombra sin
 * cambiar también el ancla de `landing-hero.tsx`.
 */
export function ComoFuncionaLanding() {
  return (
    <section id="como-funciona" className="border-divider bg-card scroll-mt-16 border-t">
      <div className={`${ANCHO} py-20 md:py-24`}>
        <h2 className="text-muted-foreground max-w-[60ch] text-lg text-pretty">{CONTENIDO.pilaresTitulo}</h2>
        <ol className="divide-divider border-divider mt-6 divide-y border-y">
          {CONTENIDO.pilares.map((pilar) => (
            <li
              key={pilar.titulo}
              className="grid items-baseline gap-x-14 gap-y-3 py-8 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] md:py-10"
            >
              <h3 className="font-display text-4xl leading-none font-semibold tracking-[-0.03em] md:text-5xl">
                {pilar.titulo}
              </h3>
              <p className="text-muted-foreground max-w-[60ch] text-base leading-relaxed text-pretty">{pilar.texto}</p>
            </li>
          ))}
        </ol>

        {/* La captura, aquí y no en el hero: enseña cómo se trabaja con lo que
            la lista acaba de describir. Con su nota de datos de demostración
            pegada, que viaja con la figura y no con la página. */}
        <figure className="mt-20">
          <div className="grid items-end gap-x-14 gap-y-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <h3 className={H2_LANDING}>{CONTENIDO.capturaTitulo}</h3>
            <p className="text-muted-foreground max-w-[60ch] text-base leading-relaxed text-pretty">
              {CONTENIDO.capturaTexto}
            </p>
          </div>
          <div className="mt-10">
            <MarcoCaptura etiqueta={CONTENIDO.capturaEtiqueta}>
              <CapturaProducto />
            </MarcoCaptura>
          </div>
          <figcaption className="text-muted-foreground mt-3 text-xs">{CONTENIDO.capturaNota}</figcaption>
        </figure>
      </div>
    </section>
  );
}
