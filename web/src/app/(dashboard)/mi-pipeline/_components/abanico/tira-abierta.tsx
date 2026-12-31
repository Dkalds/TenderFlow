"use client";

/**
 * Lo que hay dentro de la tira abierta: hasta tres fichas enteras y el resto en
 * filas, que se despliegan al pulsarlas. Con muchas cosas se desplaza por dentro:
 * la tira no crece ni empuja lo que hay debajo.
 *
 * Con un contador puesto, lo que no cuenta va en fila. No se apaga: un texto al
 * 40 % no se lee, y sigue siendo trabajo de ese día.
 */

import * as React from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatNumber } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { BANDAS, claveDe } from "../agenda/agenda-meta";
import { cuandoDe, nombreDeTira, ROTULOS } from "./abanico-texto";
import { type Compromiso, cuantos, cuentaEn, deLaTira, type Tira } from "./abanico-tiras";
import { Ficha, FilaCompromiso } from "./ficha";

/** El segundo bloque de Atrasado y el de Sin fecha: los tramos que se explican en la lista. */
const SEGUNDO = { atrasado: "plazo_pasado", sin_fecha: "en_resolucion" } as const;

export function TiraAbierta({
  tira,
  agenda,
  ahora,
  siguiente,
  onAbrir,
}: {
  tira: Tira;
  agenda: Agenda;
  ahora: Date;
  /** La primera tira con algo después de esta; solo se ofrece si esta está vacía. */
  siguiente: Tira | undefined;
  onAbrir: (tira: Tira, conPuntero: boolean) => void;
}) {
  const [desplegadas, setDesplegadas] = React.useState<readonly string[]>([]);
  const { filtro } = agenda;
  const compromisos = deLaTira(tira);

  if (agenda.isLoading) return <Skeleton className="h-28" />;
  if (compromisos.length === 0) {
    return <NadaParaHoy agenda={agenda} ahora={ahora} siguiente={siguiente} onAbrir={onAbrir} />;
  }

  const enteras = compromisos.filter((uno) => !filtro || cuentaEn(uno, filtro)).slice(0, ROTULOS);
  const primera = enteras[0] ?? compromisos[0];

  const pintar = (compromiso: Compromiso) => {
    const clave = claveDe(compromiso.item);
    const cuando = cuandoDe(compromiso.item, tira);
    const desplegada = desplegadas.includes(clave);
    return enteras.includes(compromiso) || desplegada ? (
      <Ficha
        key={clave}
        compromiso={compromiso}
        agenda={agenda}
        cuando={cuando}
        ahora={ahora}
        variante={compromiso === primera ? "default" : "outline"}
        enfocar={desplegadas.at(-1) === clave}
      />
    ) : (
      <FilaCompromiso
        key={clave}
        compromiso={compromiso}
        cuando={cuando}
        onAbrir={() => setDesplegadas((previas) => [...previas, clave])}
      />
    );
  };

  const banda = BANDAS.find(({ key }) => tira.clave in SEGUNDO && key === SEGUNDO[tira.clave as keyof typeof SEGUNDO]);

  return (
    <>
      {/* Si solo hay segundo bloque, su título ya lleva la cuenta. */}
      {compromisos.length > ROTULOS && tira.compromisos.length > 0 && (
        <p className="text-tf-body font-medium">
          {formatNumber(cuantos(compromisos))} cosas{tira.dia != null && " este día"}
        </p>
      )}
      {tira.compromisos.map(pintar)}
      {tira.segundo.length > 0 && banda && (
        <div className="text-foreground flex flex-wrap items-center gap-x-3 gap-y-2 pt-3 first:pt-0">
          <div className="min-w-[14rem] flex-1">
            <p className="text-tf-body font-semibold">
              {banda.label} · {formatNumber(tira.segundo.length)}
            </p>
            <p className="text-tf-meta max-w-prose">{banda.hint}</p>
          </div>
          {/* Con una sola, su propia ficha ya lo ofrece. */}
          {tira.clave === "atrasado" && tira.segundo.length > 1 && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => agenda.pedirRetirada(tira.segundo.map(({ item }) => item))}
            >
              Retirar las {formatNumber(tira.segundo.length)}
            </Button>
          )}
        </div>
      )}
      {tira.segundo.map(pintar)}
    </>
  );
}

function NadaParaHoy({
  agenda,
  ahora,
  siguiente,
  onAbrir,
}: Pick<React.ComponentProps<typeof TiraAbierta>, "agenda" | "ahora" | "siguiente" | "onAbrir">) {
  if (agenda.compromisos.length === 0) {
    return (
      <div className="flex flex-col items-start gap-1">
        <p className="text-tf-lede font-semibold">Nada para hoy, ni por delante.</p>
        <p className="text-tf-body max-w-prose">
          Abre oportunidades desde el Radar, o apunta una tarea en la ficha de una que ya tengas.
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="text-foreground mt-2"
          onClick={() => agenda.irAlRadar("compromisos")}
        >
          Abrir el Radar
        </Button>
      </div>
    );
  }
  const nombre = siguiente && nombreDeTira(siguiente, ahora);
  return (
    <div className="flex flex-col items-start gap-1">
      <p className="text-tf-lede font-semibold">Nada para hoy.</p>
      {siguiente && nombre && (
        <button
          type="button"
          onClick={(event) => onAbrir(siguiente, event.detail > 0)}
          className="text-tf-lede rounded-sm text-left underline underline-offset-4"
        >
          Lo siguiente, {nombre.numero ? `el ${nombre.junto[0]} ${nombre.numero}` : nombre.largo.toLowerCase()}
        </button>
      )}
    </div>
  );
}
