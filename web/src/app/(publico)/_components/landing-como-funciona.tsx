import { CONTENIDO } from "../_content/landing";
import type { PilarLanding } from "../_content/landing-tipos";
import { CapturaProducto } from "./landing-captura";
import { CtaAcceso } from "./landing-cta";
import { ANCHO } from "./landing-piel";

const TITULO = "font-display text-4xl leading-none font-semibold tracking-[-0.03em] md:text-5xl";
const TEXTO = "text-muted-foreground max-w-[60ch] text-base leading-relaxed text-pretty";

/**
 * Las tres decisiones del titular, cada una con la pantalla en la que se toma.
 *
 * La primera es la del día a día y va a todo el ancho; las otras dos se toman
 * sobre un expediente concreto y comparten renglón, con capturas de su ficha.
 *
 * El `id` es el destino del CTA secundario del hero, así que no se renombra sin
 * cambiar también el ancla de `landing-hero.tsx`.
 */
export function ComoFuncionaLanding() {
  const [donde, ...enLaFicha] = CONTENIDO.pilares;
  return (
    <section id="como-funciona" className="border-divider bg-card scroll-mt-16 border-t">
      <div className={`${ANCHO} py-20 md:py-24`}>
        <h2 className="max-w-[60ch] text-lg font-medium text-pretty">{CONTENIDO.pilaresTitulo}</h2>
        <p className="text-muted-foreground mt-1 max-w-[66ch] text-sm leading-relaxed text-pretty">
          {CONTENIDO.capturaNota}
        </p>

        <div className="border-divider mt-8 border-t pt-10">
          <div className="grid items-baseline gap-x-14 gap-y-4 md:grid-cols-2">
            <h3 className={TITULO}>{donde.titulo}</h3>
            <p className={TEXTO}>{donde.texto}</p>
          </div>
          <div className="mt-10">
            <CapturaProducto pilar={donde} />
          </div>
        </div>

        <div className="border-divider mt-16 grid gap-x-14 gap-y-16 border-t pt-10 md:grid-cols-2">
          {enLaFicha.map((pilar) => (
            <DecisionEnFicha key={pilar.titulo} pilar={pilar} />
          ))}
        </div>

        <div className="bg-primary-selected mt-16 flex flex-wrap items-center justify-between gap-x-8 gap-y-5 rounded-xl px-6 py-6 sm:px-8">
          <div className="max-w-[46ch]">
            <p className="font-display text-tf-title font-semibold">{CONTENIDO.ctaIntermedioTitulo}</p>
            <p className="text-foreground/85 mt-1 text-sm leading-relaxed">{CONTENIDO.ctaIntermedioTexto}</p>
          </div>
          <CtaAcceso utmContent="decisiones" />
        </div>
      </div>
    </section>
  );
}

function DecisionEnFicha({ pilar }: { pilar: PilarLanding }) {
  return (
    // `subgrid`: las dos capturas arrancan a la misma altura aunque un texto ocupe un renglón más.
    <div className="grid content-start gap-y-4 md:row-span-3 md:grid-rows-subgrid">
      <h3 className={TITULO}>{pilar.titulo}</h3>
      <p className={TEXTO}>{pilar.texto}</p>
      <div className="mt-4 w-full max-w-md self-start">
        <CapturaProducto pilar={pilar} />
      </div>
    </div>
  );
}
