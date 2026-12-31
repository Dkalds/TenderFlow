"use client";

import * as React from "react";
import { ChecklistGoNoGo } from "@/components/pursuits/checklist-go-no-go";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import type { LugarPaso } from "../../_lib/salida-fase";
import { FilaPlegable } from "./fila-plegable";
import { SalidaDeFase } from "./salida-fase";

/**
 * Qué pide el pliego y qué falta para salir de la fase.
 *
 * D54: el contraste con la capacidad va primero, y la decisión se toma debajo,
 * con eso delante. Solo cede el sitio cuando la ficha del pliego no trae ningún
 * requisito: entonces no hay contraste, hay un hueco, y abre lo que toca hacer.
 * Cerrada, ya no hay nada que decidir: el contraste baja a `PreparacionCerrada`.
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
  const contraste = <Contraste key="contraste" pursuit={pursuit} onAbrirPliego={onAbrirPliego} />;
  const salida = <SalidaDeFase key="salida" pursuit={pursuit} onCompletar={onCompletar} />;
  // Con `key` en los dos: al cambiar el orden se mueven, no se vuelven a montar.
  if (esTerminal(pursuit.status)) return <>{[salida]}</>;
  return <>{checklist?.requisitos_extraidos === 0 ? [salida, contraste] : [contraste, salida]}</>;
}

function Contraste({ pursuit, onAbrirPliego }: { pursuit: Pursuit; onAbrirPliego: () => void }) {
  return <ChecklistGoNoGo pursuitId={pursuit.id} licitacionId={pursuit.licitacion_id} onAbrirPliego={onAbrirPliego} />;
}

/**
 * Lo que sirvió para decidir y preparar, cuando la oportunidad ya está cerrada:
 * se consulta, pero no puede seguir pidiendo que se prepare una oferta resuelta.
 */
export function PreparacionCerrada({
  pursuit,
  onAbrirPliego,
  children,
}: {
  pursuit: Pursuit;
  onAbrirPliego: () => void;
  /** El kit, que la ficha carga aparte. */
  children: React.ReactNode;
}) {
  const [abierta, setAbierta] = React.useState(false);
  return (
    <FilaPlegable
      titulo="Checklist y kit"
      pista="Qué pedía el pliego y los documentos de la oferta"
      abierta={abierta}
      onAlternar={setAbierta}
    >
      {/* Sin su marco: ya van dentro del de la fila. */}
      <div className="flex flex-col gap-6 *:rounded-none *:border-0 *:p-0 md:*:p-0">
        <Contraste pursuit={pursuit} onAbrirPliego={onAbrirPliego} />
        {children}
      </div>
    </FilaPlegable>
  );
}
