import { obtenerHubs } from "@/lib/publico-api";
import { rutaHubCcaa, rutaHubCpv } from "@/lib/slug";
import { CONTENIDO } from "../_content/landing";
import { EnlaceIrPublico } from "./enlace-ir";
import { ANCHO, H2_LANDING } from "./landing-piel";
import { RankingHubs, type FilaRanking } from "./ranking-hubs";

/* Los primeros de cada índice: el resto está a un enlace. */
const FILAS = 6;

/**
 * Explorar los datos.
 *
 * No es un bloque de navegación decorativo: es el enlace desde la portada —la
 * página con más autoridad del sitio— hacia la superficie indexable. Sin él,
 * los hubs y las fichas quedan colgando solo del sitemap, que los hace
 * rastreables pero no les transmite relevancia.
 */
export async function ExplorarLanding() {
  // La misma petición que el mapa del hero y la franja de cifras: Next la sirve una sola vez.
  const { ccaa, cpv } = await obtenerHubs();
  const listas: Record<string, { filas: FilaRanking[]; codigo?: boolean }> = {
    "/licitaciones": { filas: ccaa.map((hub) => ({ ...hub, href: rutaHubCcaa(hub.slug) })) },
    "/cpv": {
      filas: cpv.map((hub) => ({ ...hub, nombre: hub.codigo, href: rutaHubCpv(hub.codigo) })),
      codigo: true,
    },
  };
  return (
    <section className="border-divider bg-card border-t">
      <div className={`${ANCHO} py-20 md:py-24`}>
        <h2 className={H2_LANDING}>{CONTENIDO.explorarTitulo}</h2>
        <p className="text-muted-foreground mt-5 max-w-[62ch] text-base leading-relaxed text-pretty">
          {CONTENIDO.explorarTexto}
        </p>
        <div className="mt-12 grid gap-x-14 gap-y-14 md:grid-cols-2">
          {CONTENIDO.explorar.map((destino) => {
            const { filas, codigo } = listas[destino.href];
            return (
              <div key={destino.href}>
                <h3 className="font-display text-tf-title font-semibold">
                  <EnlaceIrPublico href={destino.href} className="text-tf-title gap-2">
                    {destino.titulo}
                  </EnlaceIrPublico>
                </h3>
                <p className="text-muted-foreground mt-1.5 text-sm leading-relaxed">{destino.texto}</p>
                {filas.length > 0 && (
                  <RankingHubs
                    filas={filas.slice(0, FILAS)}
                    codigo={codigo}
                    className="border-divider mt-5 border-t pt-2"
                  />
                )}
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
