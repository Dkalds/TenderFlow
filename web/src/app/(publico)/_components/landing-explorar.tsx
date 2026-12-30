import Link from "next/link";
import { obtenerHubs } from "@/lib/publico-api";
import { rutaHubCcaa, rutaHubCpv } from "@/lib/slug";
import { CONTENIDO } from "../_content/landing";
import { EnlaceIrPublico } from "./enlace-ir";
import { ANCHO, H2_LANDING } from "./landing-piel";

/* Los primeros de cada índice: el resto está a un enlace. */
const ENLACES = 6;

/**
 * Explorar los datos, en dos renglones de enlaces.
 *
 * No es navegación decorativa: es el enlace desde la portada —la página con más
 * autoridad del sitio— hacia la superficie indexable. Sin él, los hubs y las
 * fichas quedan colgando solo del sitemap, que los hace rastreables pero no les
 * transmite relevancia. El volumen de cada uno está en su índice.
 */
export async function ExplorarLanding() {
  // La misma petición que el mapa del hero y la franja de cifras: Next la sirve una sola vez.
  const { ccaa, cpv } = await obtenerHubs();
  const indices = [
    {
      titulo: CONTENIDO.explorarCcaa,
      href: "/licitaciones",
      hubs: ccaa.map((hub) => ({ nombre: hub.nombre, href: rutaHubCcaa(hub.slug) })),
    },
    {
      titulo: CONTENIDO.explorarCpv,
      href: "/cpv",
      hubs: cpv.map((hub) => ({
        nombre: hub.nombre ? `${hub.nombre} (${hub.codigo})` : hub.codigo,
        href: rutaHubCpv(hub.codigo),
      })),
    },
  ];
  return (
    <section className="border-divider border-t">
      <div className={`${ANCHO} py-16 md:py-20`}>
        <h2 className={H2_LANDING}>{CONTENIDO.explorarTitulo}</h2>
        <p className="text-muted-foreground mt-3 text-base leading-relaxed">{CONTENIDO.explorarTexto}</p>
        <div className="divide-divider border-divider mt-8 divide-y border-y">
          {indices.map(({ titulo, href, hubs }) => (
            <div key={href} className="grid gap-x-14 gap-y-2 py-5 md:grid-cols-[minmax(0,1fr)_minmax(0,3fr)]">
              <h3>
                <EnlaceIrPublico href={href} className="text-base">
                  {titulo}
                </EnlaceIrPublico>
              </h3>
              {hubs.length > 0 && (
                // Los nombres de CPV son largos: en renglón corrido quedan descolocados.
                <ul className={href === "/cpv" ? "grid gap-x-6 sm:grid-cols-2" : "flex flex-wrap gap-x-6"}>
                  {hubs.slice(0, ENLACES).map((hub) => (
                    <li key={hub.href}>
                      <Link
                        href={hub.href}
                        className="text-muted-foreground hover:text-primary focus-visible:ring-ring inline-block rounded-sm py-1.5 text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
                      >
                        {hub.nombre}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
