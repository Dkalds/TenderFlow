"use client";

/** Lo que comparten las respuestas del Investigador: el titular sobre la banda, el papel de debajo y su vacío. */

import type { ReactNode } from "react";
import { PanelEmpty } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useAsistente } from "@/lib/asistente-store";
import { cn } from "@/lib/utils";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import type { Respuesta } from "../_hooks/use-preguntas";
import { textoAviso } from "../_lib/avisos";
import { contratosDetras, type Aviso, type Ficha, type SalidaFicha } from "../_lib/ficha";
import type { Titular } from "../_lib/frases";
import type { Marcado } from "./lista-contratos";
import { ATENUADO, Banda, LADOS } from "./sobre-banda";

/** Rotula la sección entera, que lo toma por su `id`. */
export const ID_TITULAR = "investigador-respuesta";

/** Cabe el dibujo a lo ancho, con el titular encima. El asistente, abierto, ocupa su hueco. */
export function useAncho(): boolean {
  const ancho = useMediaQuery("(min-width: 81.25rem)");
  const asistente = useAsistente((s) => s.abierto);
  return ancho && !asistente;
}

/** Lo que se dice de cualquier respuesta, sea cual sea su dibujo. */
export interface Alrededor {
  /** Lo que avisa de que puede no ser la que se pidió. */
  arriba?: ReactNode;
  /** Lo que no cubre. */
  pie?: ReactNode;
}

/** Lo que recibe la vista de cada tipo de respuesta. */
export interface PropsRespuesta extends Marcado, Alrededor {
  preguntas: PreguntasInvestigador;
  respuesta: Respuesta;
  /** La ficha que dio lo que se ve. */
  ficha: Ficha;
  /** La última que se pidió: sobre ella se corrige, aunque su respuesta no haya llegado. */
  vigente: Ficha;
}

export function Papel({ arriba, pie, children }: Alrededor & { children?: ReactNode }) {
  return (
    <div className={cn(LADOS, ATENUADO, "space-y-5 pt-5")}>
      {arriba}
      {children}
      {pie}
    </div>
  );
}

/** Lo que una respuesta no cubre, cada cosa con su número. */
export function Avisos({ avisos = [], salida }: { avisos?: Aviso[]; salida: SalidaFicha }) {
  if (avisos.length === 0) return null;
  return (
    <ul className="text-tf-meta text-muted-foreground space-y-1">
      {avisos.map((aviso) => (
        <li key={aviso.tipo}>{textoAviso(aviso, salida)}</li>
      ))}
    </ul>
  );
}

export function Titulo({
  titular: { primera, segunda, espera },
  children,
}: {
  titular: Titular;
  /** La frase de debajo. */
  children?: ReactNode;
}) {
  return (
    <div>
      <div id={ID_TITULAR}>
        <FraseBanda primera={primera} segunda={segunda} espera={espera} />
      </div>
      {children && <p className="text-tf-lede mt-2.5 max-w-[27.5rem] font-normal text-pretty">{children}</p>}
    </div>
  );
}

/** En estrecho, el texto y, debajo o a su lado, el dibujo. */
export function EnEstrecho({ texto, children }: { texto: ReactNode; children?: ReactNode }) {
  return (
    <div className="grid gap-x-8 gap-y-5 md:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
      {texto}
      {children}
    </div>
  );
}

/** Sin nada que contar puede haber contratos que cumplen y se apartaron: no se dice que no hay. */
export function SinCuenta({ preguntas: { corregir }, vigente, arriba, pie }: PropsRespuesta) {
  return (
    <>
      <Banda>
        <Titulo titular={{ primera: "No hay ningún contrato", segunda: "con el que calcularlo.", espera: false }} />
      </Banda>
      <Papel arriba={arriba} pie={pie}>
        <PanelEmpty
          title="Puede que los que cumplen no publiquen el dato"
          action={
            // Como listado: los que entraron en la cuenta son justo los que no hay.
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => corregir(contratosDetras({ ...vigente, salida: "listado" }))}
            >
              Ver los contratos
            </Button>
          }
        />
      </Papel>
    </>
  );
}

/** Quitar filtros es lo único que cambia un resultado vacío, y ya están a la vista en la caja. */
export function Vacio() {
  return <PanelEmpty title="No hay nada que enseñar" hint="Quita algún filtro, arriba, para ampliar la búsqueda." />;
}
