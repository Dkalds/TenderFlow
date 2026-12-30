import Link from "next/link";
import { obtenerHubs } from "@/lib/publico-api";
import { cn } from "@/lib/utils";
import { CONTENIDO } from "../_content/landing";
import { CtaAcceso } from "./landing-cta";
import { ENTRADA_HERO } from "./landing-piel";
import { MapaBanda } from "./mapa-comunidades";
import { CTA_SECUNDARIO } from "./piel-publica";

/**
 * Portada de la landing: la banda pino, a sangre y pegada a la cabecera, con el
 * argumento a la izquierda y el mapa de los concursos en plazo a la derecha.
 *
 * El mapa no es un adorno: son los recuentos por comunidad que devuelve la API, y
 * cada comunidad lleva a su página. Los expedientes reales van justo debajo, en
 * la hoja que monta sobre la banda (`ultimos-publicados.tsx`).
 *
 * `dark` fijo en los dos temas: es la forma de que el texto, el mapa y los
 * botones de la banda tomen las tintas medidas para fondo oscuro.
 */
export function HeroLanding() {
  return (
    <section className="dark bg-rail text-foreground overflow-hidden">
      {/* `grid-cols-1`: sin columnas declaradas la pista implícita crece con el contenido y desborda en móvil. */}
      <div className="mx-auto grid w-full max-w-6xl grid-cols-1 items-center gap-x-10 gap-y-12 px-6 pt-12 pb-28 md:pt-16 md:pb-36 lg:grid-cols-[minmax(0,13fr)_minmax(0,12fr)]">
        <div className="tf-stagger">
          <h1
            className={`${ENTRADA_HERO} font-display text-4xl leading-[1.02] font-semibold tracking-[-0.03em] text-balance sm:text-5xl xl:text-6xl`}
          >
            {CONTENIDO.h1}
          </h1>
          <p className={`${ENTRADA_HERO} text-foreground/85 mt-7 max-w-[46ch] text-lg leading-relaxed text-pretty`}>
            {CONTENIDO.subtitulo}
          </p>
          {/* Descalificar aquí y no cuatro pantallas más abajo: quien no encaja se marcha sin gastar la página. */}
          <p className={`${ENTRADA_HERO} text-muted-foreground mt-3 max-w-[46ch] text-base leading-relaxed`}>
            {CONTENIDO.heroAcotacion}
          </p>
          <div className={`${ENTRADA_HERO} mt-9 flex flex-wrap items-center gap-3`}>
            <CtaAcceso utmContent="hero" />
            <Link href="#como-funciona" className={cn(CTA_SECUNDARIO, "bg-transparent")}>
              {CONTENIDO.ctaSecundario}
            </Link>
          </div>
          <p className={`${ENTRADA_HERO} text-muted-foreground mt-6 max-w-[56ch] text-xs leading-relaxed`}>
            {CONTENIDO.notaFuentes}
          </p>
        </div>

        <MapaHero />
      </div>
    </section>
  );
}

/** Con teclado y lector: la lista de «Explorar» solo trae las primeras comunidades. */
async function MapaHero() {
  const { ccaa, en_plazo } = await obtenerHubs();
  if (ccaa.length === 0) return null;
  // Sin el recuento de abiertos, el mapa enseña el total y lo llama por su nombre.
  return <MapaBanda ccaa={ccaa} enPlazo={!!en_plazo} className="xl:-mr-16" />;
}
