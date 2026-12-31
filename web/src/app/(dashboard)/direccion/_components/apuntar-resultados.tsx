"use client";

/**
 * «¿Qué pasó con estas?»: las ofertas presentadas que siguen sin resultado, con
 * los dos botones que las cierran sin salir de aquí.
 *
 * El cierre es el mismo del tablero (`DialogoCierre`): una ganada pide su
 * importe y una perdida su motivo, que es de donde salen las cifras de arriba.
 */
import * as React from "react";
import dynamic from "next/dynamic";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { useMoverPursuit, usePursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { toast } from "@/lib/toast";
import { formatNumber } from "@/lib/utils";
import { dinero, enPalabras, type Contrato } from "../_lib/cumbre";

const DialogoCierre = dynamic(
  () => import("../../oportunidades/_components/dialogo-cierre").then((modulo) => modulo.DialogoCierre),
  { ssr: false },
);

type Pendiente = Schemas["OportunidadPendiente"];

interface Cierre {
  id: number;
  resultado: "won" | "lost";
}

/** Trae la oportunidad (hace falta su versión para cerrarla) y pide lo que falta. */
function CierrePendiente({ cierre, onCerrar }: { cierre: Cierre; onCerrar: () => void }) {
  const detalle = usePursuit(String(cierre.id));
  const mover = useMoverPursuit({ errorTitle: "No se pudo apuntar el resultado" });
  if (detalle.isError) {
    return (
      <p role="alert" className="text-tf-body text-destructive mt-2">
        No se ha podido abrir la oferta.{" "}
        <Link href={`/oportunidades/${cierre.id}`} className="underline">
          Apúntalo en su ficha
        </Link>
        .
      </p>
    );
  }
  if (!detalle.data) return null;
  return (
    <DialogoCierre
      pursuit={detalle.data}
      resultados={[cierre.resultado]}
      onCancelar={onCerrar}
      onConfirmar={(cambios) => {
        mover.mutate(
          { id: cierre.id, ...cambios },
          { onSuccess: () => toast.success(cierre.resultado === "won" ? "Ganada apuntada" : "Perdida apuntada") },
        );
        onCerrar();
      }}
    />
  );
}

export function ApuntarResultados({
  pendientes,
  total,
  presentadas = [],
  enfocar = false,
}: {
  /** De la más antigua a la más reciente; puede ser una muestra de `total`. */
  pendientes: readonly Pendiente[];
  total: number;
  /** De aquí salen el cliente y el importe, si la oferta cuenta para este año. */
  presentadas?: readonly Contrato[];
  /** La ha abierto un botón de más arriba: el foco sigue a la lista. */
  enfocar?: boolean;
}) {
  const [cierre, setCierre] = React.useState<Cierre | null>(null);
  const titular = React.useRef<HTMLHeadingElement>(null);
  React.useEffect(() => {
    if (enfocar) titular.current?.focus();
  }, [enfocar]);
  const deLaMontana = new Map(presentadas.map((contrato) => [contrato.pursuit_id, contrato]));
  if (total === 0) return null;
  return (
    <section aria-labelledby="apuntar-resultados">
      <h2
        id="apuntar-resultados"
        ref={titular}
        tabIndex={-1}
        className="font-display text-tf-title md:text-tf-display scroll-mt-6 outline-none"
      >
        {total === 1 ? "¿Qué pasó con esta oferta?" : `¿Qué pasó con estas ${enPalabras(total)}?`}
      </h2>
      <p className="text-tf-body text-muted-foreground mt-1">
        {total === 1 ? "La presentaste y sigue sin resultado." : "Las presentaste y siguen sin resultado."}
      </p>
      <ul className="divide-divider border-divider mt-3 divide-y border-t">
        {pendientes.map((pendiente) => {
          const contrato = deLaMontana.get(pendiente.pursuit_id);
          const titulo = pendiente.titulo ?? pendiente.licitacion_id;
          const nombre = contrato?.cliente ?? titulo;
          const hace = pendiente.dias == null ? null : `presentada hace ${formatNumber(pendiente.dias)} días`;
          const abrir = (resultado: Cierre["resultado"]) => setCierre({ id: pendiente.pursuit_id, resultado });
          return (
            <li
              key={pendiente.pursuit_id}
              className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-2 py-3 sm:grid-cols-[minmax(0,1fr)_auto_auto]"
            >
              <span className="min-w-0">
                <Link
                  href={`/oportunidades/${pendiente.pursuit_id}`}
                  className="text-tf-lede block truncate hover:underline"
                >
                  {nombre}
                </Link>
                <span className="text-tf-body text-muted-foreground block truncate">
                  {[contrato?.cliente ? titulo : null, hace].filter(Boolean).join(" · ")}
                </span>
              </span>
              <span className="tf-tnum text-tf-body font-semibold">
                {contrato ? dinero(contrato.importe_eur) : null}
              </span>
              <span role="group" aria-label={`Resultado de ${nombre}`} className="flex gap-2 max-sm:col-span-2">
                <Button variant="secondary" className="h-11 max-sm:flex-1" onClick={() => abrir("won")}>
                  La gané
                </Button>
                <Button variant="secondary" className="h-11 max-sm:flex-1" onClick={() => abrir("lost")}>
                  La perdí
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
      {total > pendientes.length ? (
        <Link href="/oportunidades" className="text-primary text-tf-body mt-3 inline-block hover:underline">
          {`Y ${formatNumber(total - pendientes.length)} más en Oportunidades`}
        </Link>
      ) : null}
      {cierre ? (
        <CierrePendiente key={`${cierre.id}-${cierre.resultado}`} cierre={cierre} onCerrar={() => setCierre(null)} />
      ) : null}
    </section>
  );
}
