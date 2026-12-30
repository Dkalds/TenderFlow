"use client";

import { ChecklistGoNoGo } from "@/components/pursuits/checklist-go-no-go";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { LugarPaso } from "../../_lib/salida-fase";
import { SalidaDeFase } from "./salida-fase";

/**
 * Qué pide el pliego y qué falta para salir de la fase.
 *
 * D54: el contraste con la capacidad va primero, y la decisión se toma debajo,
 * con eso delante. Solo cede el sitio cuando la ficha del pliego no trae ningún
 * requisito: entonces no hay contraste, hay un hueco, y abre lo que toca hacer.
 */
export function QueToca({
  pursuit,
  onCompletar,
  onAbrirPliego,
}: {
  pursuit: Pursuit;
  onCompletar: (lugar: LugarPaso) => void;
  onAbrirPliego: () => void;
}) {
  const checklist = usePursuitChecklist(pursuit.id).data;
  const contraste = (
    <ChecklistGoNoGo
      key="contraste"
      pursuitId={pursuit.id}
      licitacionId={pursuit.licitacion_id}
      onAbrirPliego={onAbrirPliego}
    />
  );
  const salida = <SalidaDeFase key="salida" pursuit={pursuit} onCompletar={onCompletar} />;
  // Con `key` en los dos: al cambiar el orden se mueven, no se vuelven a montar.
  return <>{checklist?.requisitos_extraidos === 0 ? [salida, contraste] : [contraste, salida]}</>;
}
