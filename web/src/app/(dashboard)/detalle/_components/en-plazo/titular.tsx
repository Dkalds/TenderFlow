"use client";

import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { useEtiquetas } from "@/hooks/use-etiquetas";
import { cn } from "@/lib/utils";
import { sinPuesto } from "../../_lib/en-plazo/filtros";
import { cuantas as contar } from "../../_lib/en-plazo/orden";
import {
  enCorto,
  enSingular,
  minuscula,
  NOMBRE_PLAZO,
  quitarEnPalabras,
  TITULO_PLAZO,
  trozos,
  trozosQueCaben,
  type Trozo,
} from "../../_lib/en-plazo/titular";
import type { Contenido, Mesa } from "../../_hooks/use-mesa";

/** Lo que se abre al pulsar un trozo: el filtro del que sale. */
function editorDe({ de }: Trozo): Contenido | null {
  if (de === "q") return null;
  return de === "etiqueta" ? { tipo: "etiqueta" } : { tipo: "columna", columna: de, soloFiltro: true };
}

const ID_TITULAR = "titular-en-plazo";

/** Quien quita un filtro se queda sin el botón que ha pulsado: el foco va a lo que dice qué queda. */
export const enfocarTitular = () => document.getElementById(ID_TITULAR)?.focus({ preventScroll: true });

/** Los filtros puestos, en palabras y con el nombre de la etiqueta en vez de su número. */
export function useTrozos({ filtros, rotulo, hoy, comunidadDe, estado: { plazo } }: Mesa): Trozo[] {
  const etiquetas = useEtiquetas().data;
  return trozos(filtros, rotulo, hoy, comunidadDe, plazo).map((trozo) =>
    trozo.de === "etiqueta"
      ? { ...trozo, texto: etiquetas?.find(({ id }) => String(id) === filtros.etiqueta)?.nombre ?? "…" }
      : trozo,
  );
}

const claveDe = ({ de, fuera }: Trozo) => `${de}-${fuera ?? false}`;

/** El ancho del titular, en píxeles con la letra a su tamaño: con ella al doble cabe la mitad. */
function useAnchoDelTitular() {
  const h1 = useRef<HTMLHeadingElement>(null);
  const [ancho, setAncho] = useState(440);
  const medir = useCallback(() => {
    const letra = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
    if (h1.current?.clientWidth) setAncho(h1.current.clientWidth / letra);
  }, []);
  // En cada pintado: el observador avisa después, y la tabla bajaría un instante al salir las vistas al lado.
  useLayoutEffect(medir);
  useLayoutEffect(() => {
    const observador = new ResizeObserver(medir);
    observador.observe(h1.current!);
    return () => observador.disconnect();
  }, [medir]);
  return { h1, ancho };
}

function Quitar({ mesa, trozo, className }: { mesa: Mesa; trozo: Trozo; className?: string }) {
  return (
    <button
      type="button"
      aria-label={quitarEnPalabras(trozo)}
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

/** El texto de un trozo, que se pulsa: abre su filtro o, si es el texto buscado, lo devuelve al campo para corregirlo. */
function Editar({
  mesa,
  trozo,
  className,
  children,
}: {
  mesa: Mesa;
  trozo: Trozo;
  className: string;
  children: React.ReactNode;
}) {
  const editor = editorDe(trozo);
  return (
    <button
      type="button"
      aria-haspopup={editor ? "dialog" : undefined}
      onClick={(event) => (editor ? mesa.abrir(event.currentTarget, editor) : mesa.retomarTexto(mesa.estado.filtros.q))}
      className={className}
    >
      {children}
    </button>
  );
}

/**
 * El titular dice qué se está viendo: «42 licitaciones abiertas de SAP en Cataluña». Cada
 * trozo es el filtro del que sale: se pulsa para cambiarlo y su «×» lo quita. En móvil van
 * debajo, en fila (`TrozosMovil`), y el titular se queda en una línea.
 */
export function Titular({ mesa, cuantas, conFicha }: { mesa: Mesa; cuantas: number; conFicha: boolean }) {
  const lista = useTrozos(mesa);
  const { plazo } = mesa.estado;
  const [entero, setEntero] = useState(false);
  const { h1, ancho } = useAnchoDelTitular();
  const inicio =
    mesa.cargando || mesa.error != null || mesa.volverABuscar
      ? TITULO_PLAZO[plazo]
      : mesa.buscando
        ? `Buscando ${minuscula(TITULO_PLAZO[plazo])}`
        : contar(cuantas, ...NOMBRE_PLAZO[plazo]);
  // Más de dos líneas empujarían la tabla.
  const caben = trozosQueCaben(lista, inicio, ancho);
  const quedan = lista.length - caben;
  return (
    <h1
      ref={h1}
      id={ID_TITULAR}
      tabIndex={-1}
      aria-busy={mesa.cargando || mesa.buscando}
      className={cn(
        "font-display text-tf-title min-w-0 flex-1 basis-96 leading-tight font-semibold outline-none",
        // Con filtros, en grande no cabrían dos líneas. Sin ellos, las vistas sueltas le dejan sitio desde 79rem.
        !lista.length && !conFicha && "md:@max-6xl/banda:text-tf-display @min-[79rem]/banda:text-tf-display",
      )}
    >
      <span className="tf-tnum">{inicio}</span>
      {(entero ? lista : lista.slice(0, caben)).map((trozo) => (
        <span key={claveDe(trozo)} className="max-md:hidden">
          {" "}
          {/* Cada trozo salta de línea entero, y si no cabe en una se recorta: el menú que abre lo dice completo. */}
          <span
            className={cn(
              "inline-flex items-baseline gap-x-2 whitespace-nowrap",
              // Con más detrás, el sitio de «y 2 más».
              quedan > 0 ? "max-w-[calc(100%-4.5rem)]" : "max-w-full",
            )}
          >
            {trozo.union && (
              <span className="text-rail-muted font-medium">
                {cuantas === 1 ? enSingular(trozo.union) : trozo.union}{" "}
              </span>
            )}
            <Editar
              mesa={mesa}
              trozo={trozo}
              className="decoration-orilla hover:text-orilla -mb-1 min-w-0 truncate rounded-sm pb-1 underline decoration-2 underline-offset-[6px] transition-colors"
            >
              {trozo.texto}
            </Editar>
            <Quitar mesa={mesa} trozo={trozo} className="-ml-1.5 h-6 w-6 flex-none self-center p-1" />
          </span>
        </span>
      ))}
      {quedan > 0 && (
        <span className="max-md:hidden">
          {" "}
          <button
            type="button"
            aria-expanded={entero}
            onClick={() => setEntero(!entero)}
            className="text-rail-muted hover:text-rail-foreground text-tf-body rounded-sm px-1 font-sans font-medium underline underline-offset-4 transition-colors"
          >
            {entero ? "Ver menos" : `y ${quedan} más`}
          </button>
        </span>
      )}
    </h1>
  );
}

/** Los filtros puestos, en una fila que se desliza. */
export function TrozosMovil({ mesa }: { mesa: Mesa }) {
  const lista = useTrozos(mesa);
  if (!lista.length) return null;
  return (
    <ul className="flex [scrollbar-width:none] gap-2 overflow-x-auto px-4 py-1 md:hidden">
      {lista.map((trozo) => (
        <li
          key={claveDe(trozo)}
          className="border-rail-line text-tf-meta flex h-11 flex-none items-center rounded-md border"
        >
          <Editar mesa={mesa} trozo={trozo} className="h-full rounded-l-md pl-3">
            {enCorto(trozo)}
          </Editar>
          <Quitar mesa={mesa} trozo={trozo} className="grid h-full w-11 place-items-center" />
        </li>
      ))}
    </ul>
  );
}
