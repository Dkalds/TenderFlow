"use client";

/**
 * El asistente, desde la lista: sobre qué responderá y cómo abrirlo. Sin nada
 * marcado va en la línea de «Opciones avanzadas», al final; con algo marcado, en
 * una barra que acompaña a la lista (`page.tsx`).
 *
 * La conversación es la del asistente único de la consola, que se abre a un
 * lado sin tapar la lista (no es modal, y esta pantalla le deja el hueco): se
 * siguen marcando resultados con él abierto, y la siguiente pregunta ya va
 * sobre lo marcado. Aquí se dice el alcance —todas las licitaciones o los
 * resultados marcados, hasta tres, que se quitan desde aquí— y se ofrece la
 * pregunta obvia de cada caso.
 */

import { X } from "lucide-react";
import { alcanceDelCorpus } from "@/components/asistente/alcance";
import { ROTULO_DATO } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { OpcionesCorpus } from "@/lib/api-types";
import { MAX_EXPEDIENTES_ASISTENTE } from "@/lib/asistente-store";
import type { ExpedienteMarcado } from "../_hooks/use-investigador";

interface Props {
  /** La consulta que se buscó: se ofrece responderla tal cual. */
  consulta: string;
  /** El ámbito o los filtros de la pregunta: lo que acota la lista también acota la respuesta. */
  corpus: OpcionesCorpus;
  seleccion: ExpedienteMarcado[];
  onPreguntar: (pregunta: string, opciones?: { nueva?: boolean }) => void;
  onQuitar: (id: string) => void;
  /** Abre el asistente sobre el alcance de la barra, sin preguntar nada. */
  onAbrir: () => void;
}

export function InvestigadorAsistente({ consulta, corpus, seleccion, onPreguntar, onQuitar, onAbrir }: Props) {
  return (
    <>
      <h2 className="text-tf-body font-semibold">
        {seleccion.length === 0
          ? "Asistente"
          : `${seleccion.length} de ${MAX_EXPEDIENTES_ASISTENTE} ${seleccion.length === 1 ? "marcado" : "marcados"}`}
      </h2>
      <div className="flex min-w-0 flex-1 basis-44 flex-wrap items-center gap-1.5">
        {seleccion.length === 0 && <span className={ROTULO_DATO}>Sobre</span>}
        {seleccion.length === 0 ? (
          <span className="text-tf-meta text-muted-foreground">{alcanceDelCorpus(corpus)}</span>
        ) : (
          seleccion.map((s) => (
            <Button
              key={s.id}
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => onQuitar(s.id)}
              aria-label={`Quitar ${s.titulo} del asistente`}
              className="max-w-full"
            >
              <span className="max-w-56 truncate">{s.titulo}</span>
              <X aria-hidden="true" />
            </Button>
          ))
        )}
      </div>
      {seleccion.length > 0 ? (
        <Button className="max-md:h-11" onClick={onAbrir}>
          Preguntar por lo marcado
        </Button>
      ) : (
        <>
          {consulta && (
            <Button size="sm" variant="outline" onClick={() => onPreguntar(consulta, { nueva: true })}>
              <span className="max-w-64 truncate">Responder «{consulta}»</span>
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={onAbrir}>
            Abrir el asistente
          </Button>
        </>
      )}
    </>
  );
}
