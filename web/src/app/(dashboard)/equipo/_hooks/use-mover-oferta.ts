"use client";

import * as React from "react";
import type { OrganizationMember } from "@/hooks/use-organization";
import { useAddPursuitComment, useDeletePursuitComment } from "@/hooks/use-pursuit-comments";
import { useActualizarTarea } from "@/hooks/use-pursuit-tasks";
import { useUpdatePursuit } from "@/hooks/use-pursuits";
import { nuevaClaveIdempotencia } from "@/lib/clave-idempotencia";
import { formatNumber } from "@/lib/utils";
import { nombreCorto, type OfertaPulso } from "../_lib/personas";
import type { Actividad } from "./use-actividad";

/** Preguntar por una oferta quieta o dejarla en otras manos, y poder arrepentirse. */
export function useMoverOferta(oferta: OfertaPulso, { equipo, fijar, anotar }: Actividad) {
  const { pursuit_id: id, responsable_user_id: antes = null, tareas = [] } = oferta;
  // A quien ya no está, o ya no puede llevarla, la API no deja devolvérsela.
  const vuelve = equipo.some(({ user_id, role }) => user_id === antes && role !== "viewer");
  const comentar = useAddPursuitComment(id);
  const descomentar = useDeletePursuitComment(id);
  const cambiar = useUpdatePursuit(id, { errorTitle: "No se pudo pasar la oferta" });
  const reasignar = useActualizarTarea();
  // Reintentar tras un corte manda la misma clave: la API no duplica el mensaje.
  const clave = React.useRef(nuevaClaveIdempotencia());
  const [ocupada, empezar] = React.useTransition();

  /** Cuántas tareas no cambiaron de manos. El aviso de cada fallo lo da el global de mutaciones. */
  const pasarTareas = async (de: number, a: number): Promise<number> => {
    const suyas = tareas.find(({ user_id }) => user_id === de)?.tarea_ids ?? [];
    const pasadas = await Promise.allSettled(
      suyas.map((taskId) => reasignar.mutateAsync({ pursuitId: id, taskId, responsable_user_id: a })),
    );
    return pasadas.filter(({ status }) => status === "rejected").length;
  };

  // Se fija antes de escribir nada: al dejar de estar quieta baja en la lista, y la ficha
  // pasaría a otra con los mismos botones debajo del cursor.
  const empezarConEsta = (hacer: () => Promise<void>) => {
    fijar(id);
    empezar(hacer);
  };

  const preguntar = (body: string, texto: string) =>
    empezarConEsta(async () => {
      try {
        const comentario = await comentar.mutateAsync({ body, idempotencyKey: clave.current });
        clave.current = nuevaClaveIdempotencia();
        anotar({
          oferta: id,
          texto,
          deshacer: async () => {
            await descomentar.mutateAsync(comentario.id);
            anotar(null);
          },
        });
      } catch {
        // Lo escrito sigue en su sitio para volver a intentarlo.
      }
    });

  const pasar = (persona: OrganizationMember, soyYo: boolean) =>
    empezarConEsta(async () => {
      try {
        await cambiar.mutateAsync({ responsible_user_id: persona.user_id });
      } catch {
        return;
      }
      const sinPasar = antes == null ? 0 : await pasarTareas(antes, persona.user_id);
      const ahora = soyYo ? "Ahora la llevas tú." : `Ahora la lleva ${nombreCorto(persona)}.`;
      anotar({
        oferta: id,
        texto: sinPasar
          ? `${ahora} ${sinPasar === 1 ? "Una tarea sigue donde estaba" : `${formatNumber(sinPasar)} tareas siguen donde estaban`}.`
          : ahora,
        deshacer:
          antes == null || !vuelve
            ? undefined
            : async () => {
                await cambiar.mutateAsync({ responsible_user_id: antes });
                await pasarTareas(antes, antes);
                anotar(null);
              },
      });
    });

  return { ocupada, preguntar, pasar };
}
