import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { obtenerHubs } from "@/lib/publico-api";
import { CONTENIDO } from "../_content/landing";
import { FILA_EXPLORAR } from "./landing-piel";
import { MapaComunidades } from "./mapa-comunidades";

/**
 * Explorar los datos.
 *
 * No es un bloque de navegación decorativo: es el único enlace desde la portada
 * —la página con más autoridad del sitio— hacia la superficie indexable. Sin
 * él, los hubs y las fichas quedan colgando solo del sitemap, que los hace
 * rastreables pero no les transmite relevancia.
 *
 * La flecha es `ArrowRight`: los dos destinos son páginas del propio sitio, y
 * la diagonal (`ArrowUpRight`) se reserva para salir de TenderFlow. Al pasar el
 * ratón solo cambia de color.
 */
export async function ExplorarLanding() {
  // La misma petición que la franja de cifras: Next la sirve una sola vez.
  const { ccaa } = await obtenerHubs();
  return (
    <div className="border-divider border-t">
      <section className="mx-auto grid w-full max-w-6xl items-center gap-x-14 gap-y-10 px-6 py-16 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <div>
          <h2 className="font-display text-2xl font-semibold tracking-[-0.02em] md:text-3xl">
            {CONTENIDO.explorarTitulo}
          </h2>
          <p className="text-muted-foreground mt-3 max-w-[62ch] text-base leading-relaxed">
            {CONTENIDO.explorarTexto}
          </p>
          <div className="border-divider mt-8 border-t">
            {CONTENIDO.explorar.map((destino) => (
              <Link key={destino.href} href={destino.href} className={FILA_EXPLORAR}>
                <span className="min-w-0">
                  <span className="font-display block text-lg font-semibold tracking-[-0.01em]">{destino.titulo}</span>
                  <span className="text-muted-foreground mt-1 block text-sm leading-relaxed">{destino.texto}</span>
                </span>
                <ArrowRight
                  className="text-muted-foreground group-hover:text-primary h-4 w-4 shrink-0 transition-colors"
                  aria-hidden="true"
                />
              </Link>
            ))}
          </div>
        </div>
        {ccaa.length > 0 && <MapaComunidades ccaa={ccaa} />}
      </section>
    </div>
  );
}
