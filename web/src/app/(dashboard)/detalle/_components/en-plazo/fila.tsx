"use client";

import { memo } from "react";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Checkbox } from "@/components/ui/checkbox";
import { Pista } from "@/components/ui/pista";
import { cn } from "@/lib/utils";
import { SIN_DATO, type Columna, type Fila } from "../../_lib/en-plazo/filtros";
import { Celda, Estrella, Valor, type Herramientas } from "./celdas";

export interface PropsFila extends Herramientas {
  fila: Fila;
  indice: number;
  abierta: boolean;
  marcada: boolean;
  cursor: boolean;
  /** Publicada desde la última visita. */
  nueva: boolean;
  onAbrir: (indice: number, id: string) => void;
  onMarcar: (id: string) => void;
}

export function Nueva() {
  return (
    <Pista contenido="Publicada desde tu última visita">
      <span className="bg-foreground mt-2 block h-1.5 w-1.5 flex-none rounded-full">
        <span className="sr-only">Publicada desde tu última visita</span>
      </span>
    </Pista>
  );
}

/**
 * Una licitación en la tabla. Pulsar la fila abre su ficha; pulsar un valor, sus filtros.
 * Una parada de tabulador por fila más la casilla y la estrella.
 */
export const FilaEnPlazo = memo(function FilaEnPlazo({
  fila,
  indice,
  columnas,
  compacta,
  abierta,
  marcada,
  cursor,
  nueva,
  onAbrir,
  onMarcar,
  ...util
}: PropsFila & { columnas: readonly Columna[]; compacta: boolean }) {
  const { lic, id } = fila;
  // Lo que ya tiene su columna no se repite bajo el título.
  const debajo = (["organo", "tipo"] as const).filter((d) => !columnas.includes(d) && fila.valores[d][0] !== SIN_DATO);
  return (
    <tr
      data-detalle-row={cursor ? "cursor" : undefined}
      tabIndex={0}
      aria-selected={marcada}
      onClick={() => onAbrir(indice, id)}
      onKeyDown={(event) => {
        // Intro o Espacio en un control de la fila son de ese control.
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onAbrir(indice, id);
        }
      }}
      className={cn(
        "border-divider-subtle text-tf-body cursor-pointer border-b transition-colors duration-110 ease-out",
        compacta ? "h-9 align-middle" : "h-17 align-top [&>td]:pt-2.5",
        abierta ? "bg-primary-selected" : marcada ? "bg-primary-hover" : "hover:bg-primary-hover",
        cursor && !abierta && "ring-primary-line ring-1 ring-inset",
      )}
    >
      <td className="pl-6">
        <div className="flex items-start gap-1.5">
          <Checkbox
            className="diana-tactil relative mt-1 block h-3.5 w-3.5 pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']"
            aria-label={`Seleccionar ${lic.titulo}`}
            checked={marcada}
            onCheckedChange={() => onMarcar(id)}
            onClick={(event) => event.stopPropagation()}
          />
          <Estrella fila={fila} />
          {nueva && <Nueva />}
        </div>
      </td>
      <td className="min-w-0 px-2">
        <div className={cn("min-w-0", compacta && "flex items-baseline gap-3")}>
          <Pista contenido={lic.titulo}>
            <span
              className={cn(
                "leading-snug",
                // `text-pretty` deshace el `nowrap` de `truncate`: en una sola línea, sin él.
                compacta ? "min-w-0 truncate" : "line-clamp-2 text-pretty",
                abierta ? "font-semibold" : "font-medium",
              )}
            >
              <TituloLicitacion titulo={lic.titulo} unaLinea={compacta ? "siempre" : undefined} />
            </span>
          </Pista>
          {debajo.length > 0 && (
            <div
              className={cn(
                "text-tf-meta text-muted-foreground flex min-w-0 items-baseline gap-1.5",
                compacta && "flex-[0_1000_auto] overflow-hidden",
              )}
            >
              {debajo.map((d, i) => (
                <span key={d} className={cn("flex min-w-0 gap-1.5", d === "tipo" && "flex-none")}>
                  {i > 0 && <span aria-hidden="true">·</span>}
                  <Valor d={d} valor={fila.valores[d][0]} {...util} />
                </span>
              ))}
            </div>
          )}
        </div>
      </td>
      {columnas.map((columna, i) => (
        <td
          key={columna}
          className={cn(
            "min-w-0 px-2",
            (compacta || columna === "importe") && "whitespace-nowrap",
            columna === "importe" && "tf-tnum text-right",
            i === columnas.length - 1 && "pr-6",
          )}
        >
          <Celda fila={fila} columna={columna} compacta={compacta} {...util} />
        </td>
      ))}
    </tr>
  );
});
