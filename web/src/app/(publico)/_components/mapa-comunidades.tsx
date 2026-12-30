import Link from "next/link";
import { LeyendaMapa, MapaEspana, nombreEnMapa } from "@/components/charts/mapa-espana";
import type { Hubs } from "@/lib/publico-api";
import { rutaHubCcaa } from "@/lib/slug";
import { cn, formatNumber } from "@/lib/utils";
import { CONTENIDO } from "../_content/landing";
import { Costa } from "./costa";

/**
 * El mapa con las curvas del mar detrás, para la banda pino de la portada y del
 * índice. `junto` solo en el índice, que trae la lista entera: la de la portada
 * se corta, y allí el mapa es el único camino a varias comunidades. En móvil y a
 * media columna estrecha las cifras quedarían por debajo de 10 px: no se pintan,
 * y siguen en el nombre de cada enlace.
 */
export function MapaBanda({ className, ...mapa }: Parameters<typeof MapaComunidades>[0]) {
  return (
    <div className={cn("relative", className)}>
      <Costa className="absolute inset-x-0 top-0" />
      <MapaComunidades {...mapa} className="relative max-sm:[&_text]:hidden lg:max-xl:[&_text]:hidden" />
    </div>
  );
}

/**
 * El mapa de los anuncios publicados, con cada comunidad enlazada a su página.
 *
 * Se pinta en servidor y no lleva JavaScript propio: son enlaces dentro de un
 * SVG. Los totales son los del endpoint de hubs, sin sumar nada (ADR-014); una
 * comunidad por debajo del umbral del backend no trae hub, y aquí queda en gris
 * y sin enlace.
 *
 * `junto` a una lista con los mismos enlaces: el mapa sale del recorrido del
 * teclado y del lector de pantalla, que ya tienen la lista.
 *
 * `enPlazo` pinta los concursos que todavía admiten ofertas en vez del total,
 * que lo domina quien publica también lo ya cerrado.
 */
export function MapaComunidades({
  ccaa,
  junto = false,
  enPlazo = false,
  className,
}: {
  ccaa: Hubs["ccaa"];
  junto?: boolean;
  enPlazo?: boolean;
  className?: string;
}) {
  const cuenta = (hub: Hubs["ccaa"][number]) => (enPlazo ? (hub.en_plazo ?? 0) : hub.total);
  const titulo = enPlazo ? CONTENIDO.mapaEnPlazo : "Licitaciones";
  const hubs = new Map(ccaa.map((hub) => [nombreEnMapa(hub.nombre), hub]));
  const valores = new Map([...hubs].map(([nombre, hub]) => [nombre, cuenta(hub)]));
  return (
    <div className={className} aria-hidden={junto || undefined}>
      <MapaEspana
        valores={valores}
        region={(nombre, _valor, dibujo) => {
          const hub = hubs.get(nombre);
          if (!hub) return <g key={nombre}>{dibujo}</g>;
          return (
            <Link
              key={nombre}
              href={rutaHubCcaa(hub.slug)}
              // Diecisiete prefetch de golpe no compensan un clic.
              prefetch={false}
              tabIndex={junto ? -1 : undefined}
              // Rótulo delante: «1 concursos en plazo» no concuerda, y aquí un 1 es posible.
              aria-label={`${nombre}, ${titulo.toLowerCase()}: ${formatNumber(cuenta(hub))}`}
              className={cn(
                // `circle`: Ceuta y Melilla.
                "outline-none [&_:is(path,circle)]:transition-[stroke] [&_:is(path,circle)]:duration-150",
                "hover:[&_:is(path,circle)]:stroke-foreground focus-visible:[&_:is(path,circle)]:stroke-foreground focus-visible:[&_:is(path,circle)]:stroke-[4]",
              )}
            >
              {dibujo}
            </Link>
          );
        }}
      />
      <div className="mt-3">
        <LeyendaMapa valores={valores} titulo={titulo} />
      </div>
    </div>
  );
}
