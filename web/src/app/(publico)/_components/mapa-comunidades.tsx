import Link from "next/link";
import { LeyendaMapa, MapaEspana, nombreEnMapa } from "@/components/charts/mapa-espana";
import type { Hubs } from "@/lib/publico-api";
import { rutaHubCcaa } from "@/lib/slug";
import { cn, formatNumber } from "@/lib/utils";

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
 */
export function MapaComunidades({
  ccaa,
  junto = false,
  className,
}: {
  ccaa: Hubs["ccaa"];
  junto?: boolean;
  className?: string;
}) {
  const hubs = new Map(ccaa.map((hub) => [nombreEnMapa(hub.nombre), hub]));
  const valores = new Map([...hubs].map(([nombre, hub]) => [nombre, hub.total]));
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
              aria-label={`${nombre}: ${formatNumber(hub.total)} licitaciones`}
              className={cn(
                "outline-none [&_path]:transition-[stroke] [&_path]:duration-150",
                "hover:[&_path]:stroke-foreground focus-visible:[&_path]:stroke-foreground focus-visible:[&_path]:stroke-[4]",
              )}
            >
              {dibujo}
            </Link>
          );
        }}
      />
      <div className="mt-3">
        <LeyendaMapa valores={valores} titulo="Licitaciones" />
      </div>
    </div>
  );
}
