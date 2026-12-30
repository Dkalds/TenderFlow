import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { textoPlazo, type FilaCierre, type PlazoCierre } from "./cola-cierre-data";

/** Las filas de «Cierran en 48 h» (`cola-cierre.tsx`): en grande o densas. */

const FILA = "hover:bg-primary-hover active:bg-primary-selected transition-colors active:duration-0";

function Plazo({ plazo, className }: { plazo: PlazoCierre; className?: string }) {
  const apremia = plazo.horas === null ? plazo.dias === 0 : plazo.horas <= 24;
  return (
    <span
      className={cn(
        "tf-tnum font-semibold whitespace-nowrap",
        apremia ? "text-destructive" : "text-foreground",
        className,
      )}
    >
      {textoPlazo(plazo)}
    </span>
  );
}

/** Un cierre en grande: el título entero y, debajo, cuánto vale y cuánto queda. */
export function FilaGrande({ fila }: { fila: FilaCierre }) {
  return (
    <li className="border-divider-subtle border-t first:border-t-0">
      <EnlaceFicha idExterno={fila.id} className={cn(FILA, "-mx-2 flex flex-col gap-2 rounded-md px-2 py-2.5")}>
        <span className="min-w-0">
          <span className="text-tf-lede line-clamp-2 leading-snug font-medium">
            <TituloLicitacion titulo={fila.titulo} />
          </span>
          <span className="text-tf-meta text-muted-foreground mt-0.5 block truncate">{fila.organo}</span>
        </span>
        <span className="flex items-baseline justify-between gap-3">
          <span className="tf-tnum font-display text-tf-title font-semibold">
            {formatCompactCurrency(fila.importe)}
          </span>
          <Plazo plazo={fila} className="font-display text-tf-title" />
        </span>
      </EnlaceFicha>
    </li>
  );
}

/**
 * Un cierre en una fila de 40 px. Las tres columnas son las de su lista
 * (`subgrid`): «5 h» y «pasado mañana» no miden lo mismo, y así quedan alineadas
 * entre filas sin reservar siempre el ancho de la más larga.
 */
export function FilaDensa({ fila }: { fila: FilaCierre }) {
  return (
    <li className="border-divider-subtle col-span-3 grid h-10 grid-cols-subgrid border-t">
      <EnlaceFicha
        idExterno={fila.id}
        className={cn(FILA, "col-span-3 -mx-2 grid h-full grid-cols-subgrid items-center rounded-md px-2")}
      >
        <span className="min-w-0">
          <span className="text-tf-body block truncate font-medium">
            <TituloLicitacion titulo={fila.titulo} unaLinea="siempre" />
          </span>
          <span className="text-tf-micro text-muted-foreground block truncate">{fila.organo}</span>
        </span>
        <span className="tf-tnum text-tf-meta text-muted-foreground text-right">
          {formatCompactCurrency(fila.importe)}
        </span>
        <Plazo plazo={fila} className="text-tf-body text-right" />
      </EnlaceFicha>
    </li>
  );
}
