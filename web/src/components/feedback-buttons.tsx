"use client";

import * as React from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useVotoAsistente } from "@/hooks/use-feedback";
import { registrarEvento } from "@/lib/analytics";

/**
 * Pulgares de calidad sobre una respuesta completa del asistente.
 *
 * Módulo propio y no dentro de `chat-thread.tsx`: los requisitos de la ficha
 * (`ficha/ficha-requisitos.tsx`) solo necesitan los pulgares, y
 * importarlos de allí le metía en el First Load el hilo de chat entero con
 * react-markdown y remark-gfm.
 *
 * Hasta C5.4 el voto era **solo** un evento de telemetría: no llegaba a ninguna
 * tabla, así que se le pedía al usuario que evaluase y su evaluación se tiraba.
 * Ahora también va a `POST /feedback/asistente`, que guarda el **hash** de la
 * pregunta —no su texto— junto al modo y al voto.
 *
 * `pregunta` viaja para poder hashearla en servidor con la sal de la
 * aplicación; hashearla aquí dejaría la sal en el navegador, que es lo mismo
 * que no tenerla. Sin `pregunta` (resumen, ficha) se manda la etiqueta del modo:
 * el turno no tiene pregunta de usuario, y el hash agrupa igual.
 *
 * El fallo de red se ignora a propósito: quien vota nos hace un favor, y un
 * error en su pantalla por nuestra tabla convierte esa cortesía en un problema.
 */
export function FeedbackButtons({
  modo,
  pregunta,
  licitacionId,
}: {
  modo: "pregunta" | "resumen" | "ficha";
  pregunta?: string;
  licitacionId?: string;
}) {
  const [voted, setVoted] = React.useState<"si" | "no" | null>(null);
  const votar = useVotoAsistente();

  const vote = (util: "si" | "no") => {
    if (voted) return;
    setVoted(util);
    registrarEvento("asistente_feedback", { modo, util });
    // `mutate` no lanza: el voto ya está reflejado en la UI y un fallo aquí no es del usuario.
    votar.mutate({
      pregunta: pregunta?.trim() || `[${modo}]`,
      modo,
      voto: util,
      licitacion_id: licitacionId,
    });
  };

  return (
    <div className="mt-1.5 flex items-center gap-1" role="group" aria-label="¿Te ha servido?">
      {voted ? (
        <span className="text-tf-micro text-muted-foreground">Gracias por tu valoración.</span>
      ) : (
        <>
          <button
            type="button"
            onClick={() => vote("si")}
            aria-label="Respuesta útil"
            className="text-muted-foreground hover:bg-primary-hover hover:text-foreground grid h-8 w-8 place-items-center rounded-md transition-colors md:h-6 md:w-6"
          >
            <ThumbsUp className="h-3 w-3" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => vote("no")}
            aria-label="Respuesta no útil"
            className="text-muted-foreground hover:bg-primary-hover hover:text-foreground grid h-8 w-8 place-items-center rounded-md transition-colors md:h-6 md:w-6"
          >
            <ThumbsDown className="h-3 w-3" aria-hidden="true" />
          </button>
        </>
      )}
    </div>
  );
}
