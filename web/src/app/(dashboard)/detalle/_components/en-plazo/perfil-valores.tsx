"use client";

import { useMemo } from "react";
import { ChevronDown } from "lucide-react";
import { Pista } from "@/components/ui/pista";
import { cn, formatNumber } from "@/lib/utils";
import { conValor, type Dimension } from "../../_lib/en-plazo/filtros";
import { cuantas } from "../../_lib/en-plazo/orden";
import { valoresALaVista, valoresDe } from "../../_lib/en-plazo/repartos";
import type { Mesa } from "../../_hooks/use-mesa";

/** Los que caben en la cabecera sin quitarle otra fila a la tabla. */
const CABEN = 3;
/** Más largo, la columna puede cortarlo: se lee entero al pasar por encima. */
const LARGO = 16;

/**
 * Los valores más frecuentes de una columna, con su recuento y su barra. Se pulsa para
 * filtrar por ellos; el resto está en el menú de la columna, que abre «Ver los 17».
 */
export function PerfilValores({ mesa, d }: { mesa: Mesa; d: Dimension }) {
  const { todas, casan, filtros, rotulo, filtrar, estado, abrir } = mesa;
  const valores = useMemo(() => valoresDe(todas, filtros, d, casan), [todas, filtros, d, casan]);
  const maximo = valores.reduce((mayor, v) => Math.max(mayor, v.total), 1);
  const hayElegidos = valores.some((v) => v.dentro);

  return (
    <div className="min-w-0">
      {valoresALaVista(valores, CABEN).map(({ valor, n, total, dentro, fuera }) => {
        const nombre = rotulo(d, valor);
        // Con unos elegidos, los demás se apagan: es lo que no se está viendo.
        const apagado = fuera || (hayElegidos && !dentro);
        return (
          <button
            key={valor}
            type="button"
            aria-pressed={dentro}
            onClick={() => filtrar(conValor(estado.filtros, d, valor, fuera ? "excluye" : "alterna"))}
            className="group hover:bg-foreground/10 relative -mx-1.5 block h-6 w-[calc(100%+0.75rem)] rounded-sm px-1.5 text-left transition-colors"
          >
            <span
              className={cn(
                "text-tf-micro flex items-baseline gap-2",
                apagado ? "text-muted-foreground" : "text-foreground",
                dentro && "font-semibold",
              )}
            >
              <Pista contenido={nombre.length > LARGO && nombre}>
                <span className={cn("min-w-0 flex-1 truncate", fuera && "line-through")}>
                  {nombre}
                  <span className="sr-only">{`, ${cuantas(n)}${fuera ? ", fuera de la lista" : ""}`}</span>
                </span>
              </Pista>
              <span aria-hidden="true" className="tf-tnum">
                {formatNumber(n)}
              </span>
            </span>
            <svg aria-hidden="true" width="100%" height="3" className="mt-0.5 block">
              <rect
                width={`${Math.max(1, (total / maximo) * 100)}%`}
                height="3"
                rx="1.5"
                className="fill-foreground/15"
              />
              {n > 0 && (
                <rect
                  width={`${Math.max(1, (n / maximo) * 100)}%`}
                  height="3"
                  rx="1.5"
                  className={apagado ? "fill-foreground/30" : "fill-primary"}
                />
              )}
            </svg>
          </button>
        );
      })}
      {valores.length > CABEN && (
        <button
          type="button"
          aria-haspopup="dialog"
          onClick={(event) => abrir(event.currentTarget, { tipo: "columna", columna: d, soloFiltro: true })}
          className="text-tf-micro text-primary hover:bg-foreground/10 -mx-1.5 flex h-6 items-center gap-1 rounded-sm px-1.5 font-medium transition-colors"
        >
          Ver los {formatNumber(valores.length)}
          <ChevronDown aria-hidden="true" className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}
