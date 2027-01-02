"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { Button, buttonVariants } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useUpdatePursuit, type UpdatePursuitInput } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { seguirConElFoco } from "../../_lib/foco";
import { useFicha } from "./ficha-contexto";

// Su popover no viaja con la ficha: mientras llega, los botones están pero no abren.
const DecidirYa = dynamic(() => import("./decidir").then((modulo) => modulo.DecidirYa), {
  loading: () => (
    <Button type="button" variant="outline" disabled>
      Decidir ya
    </Button>
  ),
});
const GoYNoGo = dynamic(() => import("./decidir").then((modulo) => modulo.GoYNoGo), {
  loading: () => (
    <>
      <Button type="button" disabled>
        Go
      </Button>
      <Button type="button" variant="outline" disabled>
        No-Go
      </Button>
    </>
  ),
});

/**
 * Lo que mueve la oportunidad desde donde está, y nada más: el paso siguiente o
 * la decisión. Un PATCH con `expected_version`, igual que arrastrar en el
 * tablero; lo que no tiene vuelta atrás pregunta antes.
 */
export function BotonesFase() {
  const { pursuit, salida: lectura, irA, abrir, completar } = useFicha();
  const { salida, bloqueos, comprobando, incompleta } = lectura;
  const mover = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo mover la oportunidad" });
  const decidir = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la decisión" }, () =>
    toast.success("Decisión guardada"),
  );
  const motivoId = React.useId();

  const editable = usePuedeEscribir();

  const { accion } = salida;
  const bloqueo = accion?.tipo === "avanzar" ? accion.bloqueo : null;
  const pendientes = salida.pasos.some((paso) => paso.hecho !== true);
  // Sólido solo si consta que está todo: mientras se comprueba, o si no se pudo, no.
  const conDudas = pursuit.status === "preparing" && (pendientes || bloqueos.length > 0 || comprobando || incompleta);
  const paraDecidir = {
    version: pursuit.version,
    guardando: decidir.isPending,
    onGuardar: (cambio: UpdatePursuitInput, alGuardar: () => void) =>
      decidir.mutate(cambio, {
        onSuccess: () => {
          alGuardar();
          seguirConElFoco(pursuit.id);
        },
      }),
  };

  // Ganada, lo que toca ya no está en esta ficha: es ejecutar el contrato.
  if (pursuit.status === "won") {
    return (
      <Link href={`/oportunidades?vista=cartera&obligaciones=${pursuit.id}`} className={buttonVariants()}>
        Ver el contrato
      </Link>
    );
  }
  if (!accion || !editable) return null;
  if (pursuit.status === "go_no_go" && pursuit.decision === "pending") return <GoYNoGo {...paraDecidir} />;

  const avanzar = () => {
    if (accion.tipo === "cerrar") abrir("cerrar");
    else if (accion.destino === "submitted") abrir("presentar");
    else {
      const { destino } = accion;
      mover.mutate(
        { status: destino, expected_version: pursuit.version },
        {
          onSuccess: () => {
            toast.success(`Pasa a ${statusLabel(destino)}`);
            seguirConElFoco(pursuit.id);
          },
        },
      );
    }
  };

  return (
    <>
      {conDudas ? (
        <Button type="button" onClick={() => irA("oferta")}>
          Preparar la oferta
        </Button>
      ) : null}
      <Button
        type="button"
        variant={conDudas ? "outline" : "default"}
        disabled={bloqueo != null}
        // `aria-disabled` mientras se mueve: el botón sigue ahí con el paso siguiente, y con `disabled` perdería el foco.
        aria-disabled={mover.isPending || undefined}
        className="aria-disabled:opacity-50"
        aria-describedby={bloqueo ? motivoId : undefined}
        onClick={mover.isPending ? undefined : avanzar}
      >
        {accion.etiqueta}
      </Button>
      {pursuit.decision === "pending" && (pursuit.status === "identified" || pursuit.status === "qualifying") ? (
        <DecidirYa {...paraDecidir} />
      ) : null}
      {/* Hasta que llega el kit no se sabe qué bloqueos son suyos. */}
      {bloqueos.length > 0 && !comprobando ? (
        <Button type="button" variant="ghost" className="text-sol" onClick={() => completar("entrega")}>
          {bloqueos.length === 1 ? "Un bloqueo" : `${bloqueos.length} bloqueos`}
          {pendientes ? " más" : ""} al presentar
        </Button>
      ) : null}
      {bloqueo ? (
        <p id={motivoId} className="text-tf-body basis-full">
          {bloqueo}
        </p>
      ) : null}
    </>
  );
}
