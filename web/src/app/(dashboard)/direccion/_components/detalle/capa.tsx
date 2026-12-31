/**
 * Una capa de Detalle: la pregunta, su respuesta en una frase y, al abrirla, el
 * dibujo que la sostiene. Las seis van apiladas como los estratos de la montaña
 * de Resultado, cada una un poco más a la izquierda y más oscura que la de arriba.
 */
import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";

import { cn } from "@/lib/utils";

/** El fondo de cada capa y su escalón (`--i`). Completas y estáticas: Tailwind solo ve lo que está escrito. */
const FONDO = [
  "bg-estrato-1 [--i:5]",
  "bg-estrato-2 [--i:4]",
  "bg-estrato-3 [--i:3]",
  "bg-estrato-4 [--i:2]",
  "dark bg-estrato-5 [--i:1] [--ring:var(--sol)]",
  "dark bg-rail [--i:0] [--ring:var(--sol)]",
];
/** El escalón de cada capa se descuenta del relleno: los textos quedan en la misma vertical. */
const RELLENO = "pr-4 pl-[calc(1.5rem-var(--i)*2px)] md:pr-6 md:pl-[calc(3.5rem-var(--i)*8px)]";
const REJILLA = "md:grid md:gap-x-9 md:grid-cols-[11rem_minmax(0,1fr)] lg:grid-cols-[15rem_minmax(0,1fr)]";

/** El botón principal sobre un estrato claro: en tinta, que el verde ya es el fondo. */
export const BOTON_TINTA = "bg-foreground text-background hover:bg-foreground/85";
export const ENLACE_CAPA =
  "text-tf-body inline-flex min-h-11 items-center text-left font-medium underline underline-offset-2 hover:decoration-2 md:min-h-8";

export const idCapa = (clave: string) => `capa-${clave}`;

export function Capa({
  indice,
  clave,
  pregunta,
  respuesta,
  miniatura,
  abierta,
  onAlternar,
  lateral,
  children,
}: {
  indice: number;
  clave: string;
  pregunta: string;
  respuesta: string;
  /** El dibujo en pequeño, con la capa cerrada. */
  miniatura: ReactNode;
  abierta: boolean;
  onAlternar: () => void;
  /** Lo que se puede hacer con la respuesta: a la izquierda y, en el móvil, debajo. */
  lateral?: ReactNode;
  children: ReactNode;
}) {
  const id = idCapa(clave);
  return (
    <section
      aria-labelledby={id}
      className={cn(
        "text-foreground ml-[calc(var(--i)*4px)] rounded-tl-xl last:flex-1 md:ml-[calc(var(--i)*8px)]",
        FONDO[indice],
      )}
    >
      <h2>
        <button
          type="button"
          id={id}
          aria-expanded={abierta}
          aria-controls={abierta ? `${id}-panel` : undefined}
          onClick={onAlternar}
          className={cn(
            "group grid w-full grid-cols-[minmax(0,1fr)_1.5rem] items-center gap-x-3 gap-y-0.5 rounded-tl-xl py-3.5 text-left focus-visible:-outline-offset-4 md:min-h-19 md:grid-cols-[11rem_minmax(0,1fr)_1.5rem] md:gap-x-9 lg:grid-cols-[15rem_minmax(0,1fr)_9.375rem_1.5rem]",
            RELLENO,
            abierta && "md:items-start md:pt-6 md:pb-1",
          )}
        >
          <span className={cn("text-tf-body md:text-tf-lede font-medium", abierta && "md:pt-1.5")}>{pregunta}</span>
          <span
            className={cn(
              "font-display col-start-1 font-semibold text-balance decoration-2 underline-offset-4 group-hover:underline md:col-start-2",
              abierta ? "text-tf-title md:text-tf-hero" : "text-tf-lede md:text-tf-title",
            )}
          >
            {respuesta}
          </span>
          <span aria-hidden="true" className={cn("hidden lg:block", abierta && "invisible")}>
            {miniatura}
          </span>
          <ChevronDown
            aria-hidden="true"
            className={cn(
              "col-start-2 row-span-2 row-start-1 size-5.5 transition-transform md:col-start-3 md:row-span-1 lg:col-start-4",
              abierta && "rotate-180 md:mt-1.5",
            )}
          />
        </button>
      </h2>
      {abierta ? (
        <div id={`${id}-panel`} className={cn("animate-in fade-in-0 pt-3 pb-8", RELLENO, REJILLA)}>
          <div className="min-w-0 md:col-start-2 md:row-start-1">{children}</div>
          {lateral ? (
            <div className="flex flex-col items-start gap-3 max-md:mt-6 md:col-start-1 md:row-start-1">{lateral}</div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

export function Muestra({ className, children }: { className: string; children: ReactNode }) {
  return (
    <span className="text-tf-body flex items-center gap-2">
      <span aria-hidden="true" className={cn("flex-none", className)} />
      {children}
    </span>
  );
}
