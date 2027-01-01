"use client";

import { X } from "lucide-react";
import { useEtiquetas } from "@/hooks/use-etiquetas";
import { cn, formatNumber } from "@/lib/utils";
import { sinPuesto } from "../../_lib/en-plazo/filtros";
import { trozos, type Trozo } from "../../_lib/en-plazo/titular";
import type { Contenido, Mesa } from "../../_hooks/use-mesa";

/** Lo que se abre al pulsar un trozo: el filtro del que sale. El texto buscado no se edita, se quita. */
function editorDe({ de }: Trozo): Contenido | null {
  if (de === "q") return null;
  return de === "etiqueta" ? { tipo: "etiqueta" } : { tipo: "columna", columna: de, soloFiltro: true };
}

const ID_TITULAR = "titular-en-plazo";

/** Quien quita un filtro se queda sin el botón que ha pulsado: el foco va a lo que dice qué queda. */
export const enfocarTitular = () => document.getElementById(ID_TITULAR)?.focus({ preventScroll: true });

/** Los filtros puestos, en palabras y con el nombre de la etiqueta en vez de su número. */
export function useTrozos({ filtros, rotulo, hoy }: Mesa): Trozo[] {
  const etiquetas = useEtiquetas().data;
  return trozos(filtros, rotulo, hoy).map((trozo) =>
    trozo.de === "etiqueta"
      ? { ...trozo, texto: etiquetas?.find(({ id }) => String(id) === filtros.etiqueta)?.nombre ?? "…" }
      : trozo,
  );
}

function Quitar({ mesa, trozo, className }: { mesa: Mesa; trozo: Trozo; className?: string }) {
  return (
    <button
      type="button"
      aria-label={`Quitar «${trozo.union} ${trozo.texto}»`}
      onClick={() => {
        enfocarTitular();
        mesa.filtrar(sinPuesto(mesa.estado.filtros, trozo));
      }}
      className={cn("tf-pressable text-rail-muted hover:text-rail-foreground rounded-sm", className)}
    >
      <X aria-hidden="true" className="h-4 w-4" />
    </button>
  );
}

/**
 * El titular dice qué se está viendo: «42 licitaciones abiertas de SAP en Cataluña». Cada
 * trozo es el filtro del que sale: se pulsa para cambiarlo y su «×» lo quita. En móvil van
 * debajo, en fila (`TrozosMovil`), y el titular se queda en una línea.
 */
export function Titular({ mesa, cuantas }: { mesa: Mesa; cuantas: number }) {
  const lista = useTrozos(mesa);
  return (
    <h1
      id={ID_TITULAR}
      tabIndex={-1}
      aria-busy={mesa.cargando || mesa.buscando}
      className={cn(
        "font-display text-tf-title min-w-0 flex-1 basis-96 leading-tight font-semibold outline-none max-md:truncate",
        // Con muchos filtros, más pequeño: el titular no puede comerse la tabla que titula.
        lista.length < 3 && "md:text-tf-display",
      )}
    >
      {mesa.cargando || mesa.error != null || mesa.volverABuscar ? (
        "Licitaciones abiertas"
      ) : mesa.buscando ? (
        "Buscando licitaciones abiertas"
      ) : (
        <span className="tf-tnum">
          {formatNumber(cuantas)} {cuantas === 1 ? "licitación abierta" : "licitaciones abiertas"}
        </span>
      )}
      {lista.map((trozo) => {
        const editor = editorDe(trozo);
        return (
          <span key={`${trozo.de}-${trozo.fuera ?? false}`} className="max-md:hidden">
            {" "}
            {/* Cada trozo salta de línea entero, y si no cabe en una se recorta: el menú que abre lo dice completo. */}
            <span className="inline-flex max-w-full items-baseline gap-x-2 whitespace-nowrap">
              <span className="text-rail-muted font-medium">{trozo.union}</span>{" "}
              {editor ? (
                <button
                  type="button"
                  aria-haspopup="dialog"
                  onClick={(event) => mesa.abrir(event.currentTarget, editor)}
                  className="decoration-orilla hover:text-orilla -mb-1 min-w-0 truncate rounded-sm pb-1 underline decoration-2 underline-offset-[6px] transition-colors"
                >
                  {trozo.texto}
                </button>
              ) : (
                <span className="min-w-0 truncate">{trozo.texto}</span>
              )}
              <Quitar mesa={mesa} trozo={trozo} className="-ml-1.5 h-6 w-6 flex-none self-center p-1" />
            </span>
          </span>
        );
      })}
    </h1>
  );
}

/** Los filtros puestos, en una fila que se desliza. */
export function TrozosMovil({ mesa }: { mesa: Mesa }) {
  const lista = useTrozos(mesa);
  if (!lista.length) return null;
  return (
    <ul className="flex [scrollbar-width:none] gap-2 overflow-x-auto px-4 pb-2.5 md:hidden">
      {lista.map((trozo) => (
        <li
          key={`${trozo.de}-${trozo.fuera ?? false}`}
          className="border-rail-line text-tf-meta flex h-9 flex-none items-center rounded-md border pl-2.5"
        >
          {trozo.fuera ? `${trozo.union} ` : ""}
          {trozo.texto}
          <Quitar mesa={mesa} trozo={trozo} className="diana-tactil grid h-9 w-8 place-items-center" />
        </li>
      ))}
    </ul>
  );
}
