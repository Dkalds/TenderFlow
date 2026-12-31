"use client";

/**
 * Los contratos por renovar, bajo las tiras: están en marcha desde que se abre su
 * ventana de relicitación hasta que acaban, así que no son de un día. Metidos en
 * una tira, uno que acaba en dos meses saldría como tarea vencida.
 *
 * Primero el que antes acaba. Con un contador puesto, primero los que cuentan; y
 * si solo lo cumple uno de estos, sale ya abierto: si no, el contador diría «1» y
 * en las tiras no habría nada encendido.
 */

import * as React from "react";
import { cn } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { type AgendaContador, claveDe, CONTADORES } from "../agenda/agenda-meta";
import { finDeContrato, ROTULOS, rotuloDe, ventanaDe } from "./abanico-texto";
import { type Abanico, cuantos, cuentaEn, deLaTira } from "./abanico-tiras";
import { Ficha } from "./ficha";
import { DibujoMarca } from "./marca";

export function Cinta({ abanico, agenda, ahora }: { abanico: Abanico; agenda: Agenda; ahora: Date }) {
  const { filtro } = agenda;
  const { cinta, tiras } = abanico;
  const id = React.useId();
  const [todas, setTodas] = React.useState(false);
  const [elegida, setElegida] = React.useState<{ clave: string | null; filtro: AgendaContador | null } | null>(null);
  if (cinta.length === 0) return null;

  const cuentan = filtro ? cinta.filter((uno) => cuentaEn(uno, filtro)) : cinta;
  const enOrden = [...cuentan, ...cinta.filter((uno) => !cuentan.includes(uno))];
  const visibles = todas ? enOrden : enOrden.slice(0, ROTULOS);
  const resto = cinta.length - ROTULOS;

  const soloAqui = filtro != null && cuantos(tiras.flatMap(deLaTira), filtro) === 0;
  const deEntrada = soloAqui && cuentan.length > 0 ? claveDe(cuentan[0].item) : null;
  const abierta = elegida?.filtro === filtro ? elegida.clave : deEntrada;
  const suya = visibles.find(({ item }) => claveDe(item) === abierta);
  const frase = CONTADORES.find(({ key }) => key === filtro)?.frase;

  return (
    <section aria-label="Contratos por renovar" className="flex flex-none flex-col gap-1">
      <div className="flex flex-wrap gap-1">
        {visibles.map((compromiso) => {
          const clave = claveDe(compromiso.item);
          const enciende = cuentan.includes(compromiso);
          return (
            <button
              key={clave}
              type="button"
              aria-expanded={clave === abierta}
              aria-controls={clave === abierta ? id : undefined}
              onClick={() => setElegida({ clave: clave === abierta ? null : clave, filtro })}
              className={cn(
                "text-tf-meta flex min-h-8 min-w-0 flex-[1_1_16rem] items-center gap-2 rounded-md px-3 py-1 text-left focus-visible:ring-2 focus-visible:ring-current focus-visible:outline-none focus-visible:ring-inset max-md:min-h-11",
                enciende ? "dia-lejos-10" : "border-input bg-card text-muted-foreground border",
              )}
            >
              <DibujoMarca marca="renovar" />
              {/* Si no caben en una línea, la fecha baja a otra: el nombre no se recorta por ella. */}
              <span className="flex min-w-0 flex-wrap gap-x-2">
                <span className="max-w-full truncate font-semibold">{rotuloDe(compromiso.item)}</span>{" "}
                <span className="whitespace-nowrap">{finDeContrato(compromiso.item, ahora)}</span>
              </span>
              {filtro && enciende && <span className="sr-only">, {frase}</span>}
            </button>
          );
        })}
        {resto > 0 && (
          <button
            type="button"
            aria-expanded={todas}
            onClick={() => setTodas(!todas)}
            className="border-input bg-card text-tf-meta hover:border-primary-line min-h-8 flex-none rounded-md border px-3 font-medium transition-colors max-md:min-h-11"
          >
            {todas ? "Ver menos" : `${resto} más`}
          </button>
        )}
      </div>
      {suya && (
        <div id={id}>
          <Ficha
            key={abierta}
            compromiso={suya}
            agenda={agenda}
            cuando={ventanaDe(suya.item)}
            variante="outline"
            ahora={ahora}
          />
        </div>
      )}
    </section>
  );
}
