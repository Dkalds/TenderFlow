"use client";

/** Un día de la lista: su rótulo a la izquierda y sus filas; o el hueco de varios días sin nada. */

import * as React from "react";
import { Button } from "@/components/ui/button";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { cn, formatNumber } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { claveDe } from "../agenda/agenda-meta";
import { Fila } from "./fila";
import type { Bloque as DatosBloque } from "./reparto";
import { nombreDelDia, textoDelHueco } from "./texto";

/** Cuántas filas enseña un bloque antes del botón; los plazos pasados se acumulan y estorban más. */
const TOPE = 8;
const TOPE_RESPONDER = 3;

const ROTULOS = {
  atrasado: { titulo: "Atrasado", detalle: "" },
  responder: { titulo: "Pasó el plazo", detalle: "Falta tu respuesta" },
  // Sin mandar poner día: a los plazos que el pliego deja sin fecha no se les puede poner.
  sin_fecha: { titulo: "Sin fecha", detalle: "Todavía no tienen día" },
};

export function Bloque({
  bloque,
  agenda,
  ahora,
  ofertas,
  conResponsable,
  elegido,
  siguiente,
}: {
  bloque: DatosBloque;
  agenda: Agenda;
  ahora: Date;
  ofertas: ReadonlyMap<number, PipelineAgendaItem>;
  /** Hay más de una persona con cosas: cada fila dice quién la lleva. */
  conResponsable: boolean;
  /** El que se ha pulsado en la tira. */
  elegido: boolean;
  /** Lo que se dice en Hoy cuando no hay nada: qué es lo próximo. */
  siguiente: string | null;
}) {
  const [todas, setTodas] = React.useState(false);
  const id = React.useId();
  const marco = cn(
    "border-divider scroll-mt-3 border-t outline-none first:border-t-0",
    elegido && "bg-primary-selected ring-primary ring-2 ring-inset",
  );

  if (bloque.tipo === "hueco") {
    return (
      <section data-elegido={elegido || undefined} tabIndex={-1} className={marco}>
        <p className={cn("text-tf-meta px-4 py-2.5 @3xl:px-5", elegido ? "" : "bg-muted/40 text-muted-foreground")}>
          {textoDelHueco(bloque.desde, bloque.hasta, ahora)}
        </p>
      </section>
    );
  }

  const { tipo, filas } = bloque;
  const { titulo, detalle } = tipo === "dia" ? nombreDelDia(bloque.dia, ahora) : ROTULOS[tipo];
  const esHoy = tipo === "dia" && bloque.dia === 0;
  const tope = tipo === "responder" ? TOPE_RESPONDER : TOPE;
  // Con una sola de más, el botón ocuparía lo mismo que la fila que esconde.
  const visibles = todas || filas.length <= tope + 1 ? filas : filas.slice(0, tope);

  return (
    <section
      aria-labelledby={id}
      data-elegido={elegido || undefined}
      tabIndex={-1}
      className={cn(marco, "@3xl:grid @3xl:grid-cols-[9.5rem_minmax(0,1fr)] @5xl:grid-cols-[11rem_minmax(0,1fr)]")}
    >
      <div
        className={cn(
          "flex flex-wrap items-baseline gap-x-2 px-4 pt-3 @3xl:block @3xl:pr-3 @3xl:pb-3 @3xl:pl-5",
          tipo === "atrasado" && "text-destructive",
        )}
      >
        <h3 id={id} className="font-display text-tf-lede @5xl:text-tf-title font-semibold">
          <span className={cn(esHoy && "bg-sol text-sol-foreground -ml-2 inline-block rounded-md px-2")}>{titulo}</span>
        </h3>
        {detalle && <p className="text-tf-meta text-muted-foreground @3xl:mt-0.5">{detalle}</p>}
        {agenda.editable && tipo === "responder" && filas.length > 1 && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="max-@3xl:ml-auto @3xl:mt-2"
            onClick={() => agenda.pedirRetirada(filas.filter(({ kind }) => kind === "pursuit"))}
          >
            Retirar las {formatNumber(filas.filter(({ kind }) => kind === "pursuit").length)}
          </Button>
        )}
      </div>
      <div className="min-w-0">
        {filas.length === 0 && (
          <p className="text-tf-body text-muted-foreground px-4 pt-1 pb-3 @3xl:py-4 @3xl:pr-5 @3xl:pl-0">
            Nada para hoy.{siguiente && ` ${siguiente}`}
          </p>
        )}
        <ul aria-labelledby={id}>
          {visibles.map((item) => (
            <Fila
              key={claveDe(item)}
              item={item}
              oferta={item.pursuit_id == null ? undefined : ofertas.get(item.pursuit_id)}
              conResponsable={conResponsable}
              agenda={agenda}
              ahora={ahora}
            />
          ))}
        </ul>
        {visibles.length < filas.length && (
          <div className="border-divider-subtle border-t px-4 py-2 @3xl:pl-0">
            <Button type="button" variant="ghost" size="sm" onClick={() => setTodas(true)}>
              Ver {filas.length - visibles.length} más
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}
