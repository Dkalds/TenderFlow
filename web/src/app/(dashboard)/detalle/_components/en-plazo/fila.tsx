"use client";

import { memo } from "react";
import Link from "next/link";
import { esDelNavegador, rutaFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Checkbox } from "@/components/ui/checkbox";
import { Pista } from "@/components/ui/pista";
import { cn } from "@/lib/utils";
import { esCifra } from "../../_lib/en-plazo/catalogo";
import { SIN_DATO, type Columna, type Dimension, type Fila } from "../../_lib/en-plazo/filtros";
import { Celda, Estrella, Valor, type Herramientas } from "./celdas";
import { FIJA, FIJA_ULTIMA } from "./columnas";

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

const DEBAJO: readonly Dimension[] = ["organo", "tipo"];
/** En una línea cabe uno: el órgano, que es lo que distingue dos títulos iguales. */
const AL_LADO: readonly Dimension[] = ["organo"];

/**
 * Una licitación en la tabla. Pulsar la fila abre su ficha; pulsar un valor, sus filtros.
 * Una parada de tabulador por fila más la casilla y la estrella.
 */
export const FilaEnPlazo = memo(function FilaEnPlazo({
  fila,
  indice,
  columnas,
  fuera,
  compacta,
  sinNegocio,
  abierta,
  marcada,
  cursor,
  nueva,
  onAbrir,
  onMarcar,
  onEnfocar,
  ...util
}: PropsFila & {
  columnas: readonly Columna[];
  fuera: readonly Columna[];
  compacta: boolean;
  /** No se han podido contar los contratos basados. */
  sinNegocio: boolean;
  onEnfocar: (indice: number) => void;
}) {
  const { lic, id } = fila;
  /** Con Ctrl o ⌘, en otra pestaña, como el enlace del título. */
  const abrirFicha = (event: { ctrlKey: boolean; metaKey: boolean }) => {
    if (event.ctrlKey || event.metaKey) window.open(rutaFicha(id), "_blank", "noopener");
    else onAbrir(indice, id);
  };
  // Lo que ya tiene su columna no se repite bajo el título.
  const debajo = (compacta ? AL_LADO : DEBAJO).filter((d) => !columnas.includes(d) && fila.valores[d][0] !== SIN_DATO);
  return (
    <tr
      data-detalle-row={cursor ? "cursor" : undefined}
      tabIndex={0}
      aria-selected={marcada}
      // El cursor de J/K y el foco son la misma fila: se llegue con el ratón o con el tabulador.
      onFocus={() => onEnfocar(indice)}
      onClick={abrirFicha}
      onKeyDown={(event) => {
        // Intro o Espacio en un control de la fila son de ese control.
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          abrirFicha(event);
        }
      }}
      className={cn(
        // El tinte va en la imagen y el papel en el color: así el fondo que heredan las columnas fijas es opaco.
        "border-divider-subtle text-tf-body bg-background cursor-pointer border-b bg-linear-to-r",
        compacta ? "h-9 align-middle" : "h-17 align-top [&>td]:pt-2.5",
        abierta
          ? "from-primary-selected to-primary-selected"
          : marcada || cursor
            ? "from-primary-hover to-primary-hover"
            : "hover:from-primary-hover hover:to-primary-hover",
        // Pulsar un control de la fila no es pulsar la fila.
        "[&:active:not(:has(button:active))]:from-primary-selected [&:active:not(:has(button:active))]:to-primary-selected",
        cursor && "contorno-fila",
      )}
    >
      <td className={cn("left-0 pl-6", FIJA)}>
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
      <td className={cn("left-22 min-w-0 px-2", FIJA, FIJA_ULTIMA)}>
        <div className={cn("relative min-w-0", compacta && "flex items-baseline gap-3")}>
          {marcada && cursor && (
            // La barra de la selección va detrás de toda la lista: con el tabulador, a cientos de paradas.
            <button
              type="button"
              className="bg-background border-ring absolute top-0 left-0 z-10 rounded-md border px-2 py-0.5 font-medium not-focus:sr-only"
              onClick={(event) => {
                event.stopPropagation();
                document.querySelector<HTMLElement>("[data-seleccion]")?.focus();
              }}
            >
              Ir a la selección
            </button>
          )}
          <Pista contenido={lic.titulo}>
            <Link
              href={rutaFicha(id)}
              prefetch={false}
              // La parada del tabulador es la fila.
              tabIndex={-1}
              // Y el foco, también: Intro, Espacio y las flechas son suyos.
              onFocus={(event) => {
                // Sin esto la pista se abriría con el foco ya en la fila, y el primer Esc la cerraría a ella.
                event.preventDefault();
                event.currentTarget.closest("tr")?.focus({ preventScroll: true });
              }}
              onClick={(event) => {
                if (esDelNavegador(event)) event.stopPropagation();
                else event.preventDefault();
              }}
              className={cn(
                "leading-snug",
                // `text-pretty` deshace el `nowrap` de `truncate`: en una sola línea, sin él.
                compacta ? "min-w-0 truncate" : "line-clamp-2 text-pretty",
                abierta ? "font-semibold" : "font-medium",
              )}
            >
              <TituloLicitacion titulo={lic.titulo} unaLinea={compacta ? "siempre" : undefined} />
            </Link>
          </Pista>
          {debajo.length > 0 && (
            <div
              className={cn(
                "text-tf-meta text-muted-foreground flex min-w-0 items-baseline gap-1.5",
                compacta && "max-w-2/5 flex-none",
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
            (compacta || esCifra(columna)) && "whitespace-nowrap",
            esCifra(columna) && "tf-tnum text-right",
            i === columnas.length - 1 && "pr-6",
            fuera.includes(columna) && "max-lg:hidden",
          )}
        >
          <Celda fila={fila} columna={columna} compacta={compacta} sinNegocio={sinNegocio} {...util} />
        </td>
      ))}
    </tr>
  );
});
