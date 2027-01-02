"use client";

import dynamic from "next/dynamic";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { useUpdatePursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { resultadosPermitidos } from "../../_lib/flujo";
import { seguirConElFoco } from "../../_lib/foco";
import { useFicha, type Dialogo } from "./ficha-contexto";

// Traen Radix, y el editor completo además zod: solo pesan si se abren.
const DialogoCierre = dynamic(() => import("../../_components/dialogo-cierre").then((m) => m.DialogoCierre), {
  ssr: false,
});
const DialogoPresentada = dynamic(
  () => import("../../_components/dialogo-presentada").then((m) => m.DialogoPresentada),
  { ssr: false },
);
const PresentacionComite = dynamic(() => import("./presentacion-comite").then((m) => m.PresentacionComite), {
  ssr: false,
});
const DialogoEditar = dynamic(() => import("./dialogo-editar").then((m) => m.DialogoEditar), { ssr: false });

/** Lo que se abre encima de la ficha. Uno a la vez, y aquí: así sigue abierto aunque cambie la vista de debajo. */
export function DialogosFicha({ dialogo, onCerrar }: { dialogo: Dialogo | null; onCerrar: () => void }) {
  const { pursuit } = useFicha();
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo mover la oportunidad" });
  switch (dialogo) {
    case null:
      return null;
    case "cerrar":
      return (
        <DialogoCierre
          pursuit={pursuit}
          resultados={resultadosPermitidos(pursuit)}
          onCancelar={onCerrar}
          onConfirmar={(cambios) => {
            onCerrar();
            actualizar.mutate(cambios, {
              onSuccess: () => {
                toast.success(`Pasa a ${statusLabel(cambios.status)}`);
                seguirConElFoco(pursuit.id);
              },
            });
          }}
        />
      );
    // También con la fase ya cambiada: el diálogo dice si la movió otra persona.
    case "presentar":
      return <DialogoPresentada pursuit={pursuit} onCerrar={onCerrar} />;
    case "comite":
      return <PresentacionComite pursuit={pursuit} onCerrar={onCerrar} />;
    default:
      return <DialogoEditar que={dialogo} pursuit={pursuit} onCerrar={onCerrar} />;
  }
}
