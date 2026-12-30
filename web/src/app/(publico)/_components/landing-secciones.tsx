import { CONTENIDO } from "../_content/landing";
import type { EnlaceLanding, IconoLanding, SeccionLanding } from "../_content/landing-tipos";
import { EnlaceIrPublico } from "./enlace-ir";
import { FiguraScoring } from "./figura-scoring";
import { CtaAcceso } from "./landing-cta";
import { ANCHO, H2_LANDING } from "./landing-piel";
import { MuroFamilias } from "./muro-familias";

/**
 * Cuerpo en detalle: tres secciones y cada una con la forma de lo que cuenta.
 * El corpus es un muro de nombres; el scoring, la figura de sus pesos y sus
 * bandas; el flujo, dos pasos y lo que los rodea.
 *
 * Qué forma toca lo decide `seccion.icono`, que es una clave y no una posición:
 * reordenar el copy no descoloca nada.
 */
const FORMA: Partial<Record<IconoLanding, (props: { seccion: SeccionLanding }) => React.ReactNode>> = {
  corpus: SeccionCorpus,
  scoring: SeccionScoring,
  flujo: SeccionFlujo,
};

function Enlaces({ enlaces }: { enlaces?: EnlaceLanding[] }) {
  if (!enlaces) return null;
  return (
    <div className="mt-8 flex flex-col gap-3">
      {enlaces.map((enlace) => (
        <EnlaceIrPublico key={enlace.href} href={enlace.href}>
          {enlace.texto}
        </EnlaceIrPublico>
      ))}
    </div>
  );
}

function Parrafos({ parrafos }: { parrafos: string[] }) {
  return parrafos.map((parrafo) => (
    <p key={parrafo} className="text-muted-foreground max-w-[66ch] text-base leading-relaxed text-pretty">
      {parrafo}
    </p>
  ));
}

function SeccionCorpus({ seccion }: { seccion: SeccionLanding }) {
  return (
    <section className="border-divider border-t">
      <div className={`${ANCHO} grid gap-x-14 gap-y-12 py-20 md:py-24 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]`}>
        <div>
          <h2 className={H2_LANDING}>{seccion.h2}</h2>
          <div className="mt-6 space-y-4">
            <Parrafos parrafos={seccion.parrafos} />
          </div>
          <Enlaces enlaces={seccion.enlaces} />
        </div>
        <MuroFamilias />
        <ul className="border-divider grid gap-x-10 gap-y-6 border-t pt-8 md:grid-cols-3 lg:col-span-2">
          {seccion.bullets.map((bullet) => (
            <li key={bullet} className="text-foreground/85 text-sm leading-relaxed text-pretty">
              {bullet}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function SeccionScoring({ seccion }: { seccion: SeccionLanding }) {
  return (
    <section className="border-divider bg-card border-y">
      <div className={`${ANCHO} py-20 md:py-24`}>
        <h2 className={`${H2_LANDING} max-w-[26ch]`}>{seccion.h2}</h2>
        <FiguraScoring className="mt-12" />
        <div className="mt-14 grid gap-x-14 gap-y-10 lg:grid-cols-[minmax(0,8fr)_minmax(0,5fr)]">
          <div>
            <div className="space-y-4">
              <Parrafos parrafos={seccion.parrafos} />
            </div>
            <Enlaces enlaces={seccion.enlaces} />
          </div>
          <ul className="divide-divider-subtle border-divider-subtle divide-y border-y">
            {seccion.bullets.map((bullet) => (
              <li key={bullet} className="text-foreground/85 py-4 text-sm leading-relaxed text-pretty">
                {bullet}
              </li>
            ))}
          </ul>
        </div>
        <CtaIntermedio />
      </div>
    </section>
  );
}

/**
 * Único punto de conversión intermedio, justo tras leer de dónde sale cada
 * número, que es el momento de más intención. No se reparte por las demás
 * secciones: un reclamo cada dos párrafos convierte el argumento en folleto.
 */
function CtaIntermedio() {
  return (
    <div className="bg-primary-selected mt-16 flex flex-wrap items-center justify-between gap-x-8 gap-y-5 rounded-xl px-6 py-6 sm:px-8">
      <div className="max-w-[46ch]">
        <p className="font-display text-tf-title font-semibold">{CONTENIDO.ctaIntermedioTitulo}</p>
        <p className="text-foreground/85 mt-1 text-sm leading-relaxed">{CONTENIDO.ctaIntermedioTexto}</p>
      </div>
      <CtaAcceso utmContent="intermedio" />
    </div>
  );
}

function SeccionFlujo({ seccion }: { seccion: SeccionLanding }) {
  return (
    <section>
      <div className={`${ANCHO} grid gap-x-14 gap-y-10 py-20 md:py-24 lg:grid-cols-[minmax(0,5fr)_minmax(0,8fr)]`}>
        <div className="lg:sticky lg:top-24 lg:self-start">
          <h2 className={H2_LANDING}>{seccion.h2}</h2>
          <Enlaces enlaces={seccion.enlaces} />
        </div>
        <div>
          <div className="space-y-6">
            {seccion.parrafos.map((parrafo) => (
              <p key={parrafo} className="max-w-[56ch] text-lg leading-relaxed text-pretty">
                {parrafo}
              </p>
            ))}
          </div>
          <ul className="divide-divider border-divider mt-10 divide-y border-y">
            {seccion.bullets.map((bullet) => {
              // «Renovaciones: contratos que…»: lo de delante de los dos puntos es el nombre de la función.
              const [nombre, resto] = bullet.split(/:\s(.*)/);
              return (
                <li key={bullet} className="text-muted-foreground py-4 text-base leading-relaxed">
                  {resto ? (
                    <>
                      <strong className="text-foreground font-semibold">{nombre}:</strong> {resto}
                    </>
                  ) : (
                    bullet
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </section>
  );
}

export function SeccionesLanding() {
  return CONTENIDO.secciones.map((seccion) => {
    const Forma = FORMA[seccion.icono];
    return Forma ? <Forma key={seccion.h2} seccion={seccion} /> : null;
  });
}
