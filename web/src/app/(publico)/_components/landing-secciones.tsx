import { CONTENIDO } from "../_content/landing";
import type { EnlaceLanding } from "../_content/landing-tipos";
import { EnlaceIrPublico } from "./enlace-ir";
import { FiguraScoring } from "./figura-scoring";
import { CtaAcceso } from "./landing-cta";
import { ANCHO, H2_LANDING } from "./landing-piel";
import { MuroFamilias } from "./muro-familias";

/* El cuerpo en detalle, después de las tres decisiones: lo que se hace con un
 * concurso cuando ya se ha elegido, y de dónde salen los números. */

function Enlaces({ enlaces }: { enlaces: EnlaceLanding[] }) {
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

/** Del pliego a la oferta: el argumento fijo a la izquierda y las funciones por su nombre. */
export function FlujoLanding() {
  const { h2, parrafos, funciones, enlaces } = CONTENIDO.flujo;
  return (
    <section className="border-divider border-t">
      <div className={`${ANCHO} grid gap-x-14 gap-y-10 py-20 md:py-24 lg:grid-cols-[minmax(0,5fr)_minmax(0,8fr)]`}>
        <div className="lg:sticky lg:top-24 lg:self-start">
          <h2 className={H2_LANDING}>{h2}</h2>
          <div className="mt-6 space-y-4">
            <Parrafos parrafos={parrafos} />
          </div>
          <Enlaces enlaces={enlaces} />
        </div>
        <dl className="divide-divider border-divider divide-y border-y">
          {funciones.map(({ nombre, texto }) => (
            <div key={nombre} className="grid gap-x-8 gap-y-1 py-5 sm:grid-cols-[11rem_minmax(0,1fr)]">
              <dt className="text-base leading-relaxed font-semibold">{nombre}</dt>
              <dd className="text-muted-foreground max-w-[60ch] text-base leading-relaxed text-pretty">{texto}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

/** De dónde sale el dato: qué entra (el muro de familias) y cómo puntúa (la figura de los pesos). */
export function DatoLanding() {
  const { h2, parrafos, enlaces } = CONTENIDO.dato;
  return (
    <section className="border-divider bg-card border-y">
      <div className={`${ANCHO} py-20 md:py-24`}>
        <div className="grid gap-x-14 gap-y-12 lg:grid-cols-2">
          <div>
            <h2 className={H2_LANDING}>{h2}</h2>
            <div className="mt-6 space-y-4">
              <Parrafos parrafos={parrafos} />
            </div>
            <Enlaces enlaces={enlaces} />
            <div className="mt-8">
              <CtaAcceso utmContent="dato" />
            </div>
          </div>
          <MuroFamilias />
        </div>
        <FiguraScoring className="border-divider mt-16 border-t pt-12" />
      </div>
    </section>
  );
}
