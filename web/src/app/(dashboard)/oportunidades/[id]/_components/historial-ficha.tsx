"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { PanelLoading } from "@/components/console/panel";
import type { ActorConocido } from "@/components/pursuits/pursuit-activity";
import { usePursuitKit } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import { FilaPlegable } from "./fila-plegable";

// Va al pie del Resumen, fuera de la primera pantalla: no paga en el First Load.
const PursuitActivity = dynamic(
  () => import("@/components/pursuits/pursuit-activity").then((modulo) => modulo.PursuitActivity),
  { loading: () => <PanelLoading height={140} /> },
);

/**
 * El historial de la oportunidad, con los nombres que el ledger no guarda.
 *
 * `pursuit_events` se persistía desde v61 y no lo pintaba ninguna pantalla: en
 * un espacio compartido nadie veía quién había movido qué. Por eso llega
 * abierto. Los actores son ids (los nombres, de los miembros de la organización)
 * y los marcados del kit guardan la clave del documento, no su nombre: el nombre
 * sale del kit, que la ficha ya tiene en caché (`PrecargaFicha`), así que no
 * añade petición.
 */
export function HistorialFicha({ pursuit, miembros }: { pursuit: Pursuit; miembros: readonly ActorConocido[] }) {
  const [abierto, setAbierto] = React.useState(true);
  const kit = usePursuitKit(pursuit.id);
  const kitNombres = React.useMemo(
    () => new Map((kit.data?.items ?? []).map((item) => [item.clave, item.nombre])),
    [kit.data],
  );

  return (
    <FilaPlegable titulo="Historial" pista="Quién cambió qué, y cuándo" abierta={abierto} onAlternar={setAbierto}>
      <PursuitActivity events={pursuit.events} miembros={miembros} kitNombres={kitNombres} />
    </FilaPlegable>
  );
}
