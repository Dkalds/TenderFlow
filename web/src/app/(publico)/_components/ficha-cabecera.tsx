import Link from "next/link";
import type { LicitacionPublica } from "@/lib/publico-api";
import { ESTADO_LABELS } from "@/lib/estados";
import { fuenteOrigen } from "@/lib/fuentes";
import { cn } from "@/lib/utils";
import { BandaPagina } from "./banda-pagina";

/** Una miga de pan: el mismo par que alimenta el JSON-LD de la ficha. */
export interface Miga {
  nombre: string;
  ruta: string;
}

/* Chip de metadato: `rounded-md` como todo chip de la casa (la píldora es para
 * puntos y avatares), sin fondo translúcido. */
const CHIP = "border-divider inline-flex items-center rounded-md border px-2 py-1 text-sm";

/**
 * Cabecera de la ficha pública: migas, título y procedencia.
 *
 * Las migas se reciben ya construidas porque la página las necesita también
 * para el `BreadcrumbList` del JSON-LD: construirlas aquí obligaría a tener dos
 * listas, y una miga que se pinta distinta de la que se marca es exactamente lo
 * que Google trata como marcado que no describe la página.
 *
 * El estado se busca en `ESTADO_LABELS` porque la API lo devuelve como código
 * (`AGR`, `EJEC`, `RES`) y publicar el código es publicar jerga interna del
 * emisor: el que no tiene etiqueta no se pinta. La fuente es la de verdad
 * (`fuenteOrigen`): PSCP, Euskadi y Galicia no son PLACSP.
 */
export function CabeceraFicha({ lic, migas }: { lic: LicitacionPublica; migas: Miga[] }) {
  const estado = ESTADO_LABELS[lic.estado?.trim() ?? ""];
  const fuente = fuenteOrigen(lic.fuente);
  return (
    <BandaPagina
      titulo={lic.titulo}
      antes={
        <nav aria-label="Migas de pan" className="text-muted-foreground mb-7 text-sm">
          <ol className="flex items-center gap-2">
            {migas.slice(0, -1).map((miga) => (
              <li key={miga.ruta} className="flex flex-none items-center gap-2">
                <Link
                  href={miga.ruta}
                  className="hover:text-foreground focus-visible:ring-ring inline-flex min-h-8 items-center rounded-sm transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
                >
                  {miga.nombre}
                </Link>
                <span aria-hidden="true">›</span>
              </li>
            ))}
            <li className="min-w-0 truncate">{lic.titulo}</li>
          </ol>
        </nav>
      }
    >
      <p className="text-foreground/85 mt-6 flex flex-wrap items-center gap-2">
        {estado && <span className={cn(CHIP, "text-foreground font-medium")}>{estado}</span>}
        {fuente && <span className={CHIP}>{fuente.nombre}</span>}
        {lic.expediente && (
          <span className={CHIP}>
            Exp.&nbsp;<span className="font-mono">{lic.expediente}</span>
          </span>
        )}
      </p>
    </BandaPagina>
  );
}
