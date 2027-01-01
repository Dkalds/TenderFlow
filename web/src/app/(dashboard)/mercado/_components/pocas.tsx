"use client";

import { EnlaceIr, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { hrefHistorico } from "@/lib/enlaces-licitaciones";
import { cn, formatDate } from "@/lib/utils";
import { enFrase, euros, filtrosDe, POCAS, type Ambito } from "../_lib/cifras";

/** Con menos de veinte no hay medias que dar: se enseñan las que hay. */
export function Pocas({ ambito }: { ambito: Ambito }) {
  const { recientes = [], recientes_fuera: fuera, actual, en_plazo: abiertas } = ambito;
  const todas = recientes.length >= actual + fuera;
  const cuales = recientes.length === 1 ? "Esta es la única." : `Estas son ${todas ? "todas" : "las más recientes"}.`;
  return (
    <section className={cn(SUPERFICIE_PANEL, "px-4 py-5 md:px-7 md:py-6")}>
      <h3 className="font-display text-tf-title text-balance">
        {actual + fuera + abiertas === 0
          ? `Nadie ha publicado nada de ${enFrase(ambito)} en un año`
          : "Son muy pocas para hablar de un presupuesto típico"}
      </h3>
      <p className="text-tf-body text-muted-foreground mt-1 max-w-[65ch] text-pretty">
        Con menos de {POCAS} al año, una sola licitación mueve cualquier media. {recientes.length > 0 && cuales}
      </p>
      <ul className="divide-divider-subtle mt-3 divide-y">
        {recientes.map((l) => (
          <li
            key={l.id_externo}
            className="text-tf-body grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-0.5 py-2.5 @3xl:grid-cols-[minmax(0,1fr)_7rem_8rem] @3xl:items-center"
          >
            <span className="col-span-full @3xl:col-span-1">
              <EnlaceFicha
                idExterno={l.id_externo}
                className="hover:text-primary line-clamp-2 underline-offset-4 hover:underline"
              >
                <TituloLicitacion titulo={l.titulo} />
              </EnlaceFicha>
              {l.fuera_del_total && (
                <span className="text-tf-meta text-muted-foreground block">
                  Fuera del total: su plataforma aún no tiene el año anterior completo
                </span>
              )}
            </span>
            <span className="text-muted-foreground">{formatDate(l.fecha_publicacion)}</span>
            <span className="text-right font-medium">{euros(l.importe)}</span>
          </li>
        ))}
      </ul>
      <EnlaceIr href={hrefHistorico(filtrosDe(ambito))} className="mt-3">
        {recientes.length === 1 ? "Verla" : "Verlas"} en Licitaciones
      </EnlaceIr>
    </section>
  );
}
