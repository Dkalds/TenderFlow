"use client";

import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { resumenKit, useControlOferta, usePursuitKit } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import { bloqueosAparte } from "../_lib/bloqueos-entrega";
import { salidaDeFase, type SalidaFase } from "../_lib/salida-fase";

export interface SalidaConControl {
  salida: SalidaFase;
  /** Lo que frena la entrega y no es ya un paso de la lista. */
  bloqueos: string[];
  /** Todavía no se sabe todo lo que falta: no se puede decir que no falta nada. */
  comprobando: boolean;
  /** Se está leyendo algo, aunque haya una copia anterior que enseñar. */
  refrescando: boolean;
  /** Alguna comprobación no se pudo leer, aunque quede una copia anterior: puede ser vieja. */
  incompleta: boolean;
}

/**
 * Lo que falta para salir de la fase, con el kit, el contraste y el control de
 * entrega. Son los mismos hooks que los paneles de la ficha, así que allí
 * comparten caché y no añaden peticiones.
 */
export function useSalidaFase(pursuit: Pursuit): SalidaConControl {
  const kit = usePursuitKit(pursuit.id);
  const contraste = usePursuitChecklist(pursuit.id);
  const preparando = pursuit.status === "preparing";
  const control = useControlOferta(pursuit.id, preparando).consulta;
  const consultas = preparando ? [kit, contraste, control] : [kit, contraste];
  const resumen = kit.data ? resumenKit(kit.data) : undefined;
  // Son dos lecturas y una puede ser más vieja: los documentos pendientes del
  // control solo se callan si el paso del kit ya dice que falta alguno, o si se
  // está releyendo porque el kit acaba de cambiar.
  const loDiceElKit = control.isFetching || (resumen !== undefined && resumen.listos < resumen.total);

  return {
    salida: salidaDeFase(pursuit, {
      kit: resumen,
      contraste: contraste.data
        ? {
            requisitos_extraidos: contraste.data.requisitos_extraidos,
            desconocido_extraidos: contraste.data.desconocido_extraidos,
          }
        : undefined,
    }),
    bloqueos:
      preparando && control.data
        ? bloqueosAparte(loDiceElKit ? control.data : { ...control.data, requisitos: [] }, pursuit)
        : [],
    comprobando: consultas.some((consulta) => consulta.isPending),
    refrescando: consultas.some((consulta) => consulta.isPending || consulta.isFetching),
    // Sin conexión la relectura se queda en pausa y no da error.
    incompleta: consultas.some((consulta) => consulta.error != null || consulta.isPaused),
  };
}
