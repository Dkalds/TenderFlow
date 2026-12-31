"use client";

/**
 * El control «Seguir», uno solo, para expedientes, empresas y CPV.
 *
 * ADR-031 §C: «Radar, Detalle, Empresas y Órganos usan el mismo componente. Un
 * control que se comporta distinto en dos pantallas es dos controles». Desde
 * 2026-09-19 lo es: la estrella del expediente (Radar y /detalle) y la
 * vigilancia de empresa (competidores, y /empresas desde 2026-09-24, que hasta
 * entonces mantenía un botón propio) pasan por aquí, y los órganos por
 * `BotonSeguirOrgano`; el botón de los dos es `ControlSeguir`. Lo que cambia entre
 * pantallas es la **piel** (icono, texto, clases); el comportamiento es uno.
 *
 * A qué endpoint va cada tipo lo decide `useSeguimiento` (ver su cabecera):
 * mientras dura la fase de escritura doble de ADR-031 §B, un favorito sigue
 * entrando por `/watchlist/items` y una empresa por `/competitive/watchlist`,
 * que escriben su tabla y `follows`. El componente no lo sabe ni lo necesita.
 *
 * **Optimista y reversible.** El estado cambia en el frame del clic y vuelve
 * solo si el servidor dice que no. Un spinner de 300 ms en un botón de
 * alternar se percibe como que la aplicación va lenta.
 */

import * as React from "react";

import { ControlSeguir, type AspectoSeguir, type BotonNativo, type IconoSeguir } from "@/components/control-seguir";
import { useSeguimiento } from "@/hooks/use-seguimiento";
import type { FollowKind, TargetType } from "@/hooks/use-follows";

export interface SeguirBotonProps extends BotonNativo, AspectoSeguir {
  ref?: React.Ref<HTMLButtonElement>;
  targetType: TargetType;
  targetId: string;
  /**
   * Ids equivalentes que se siguen y se dejan de seguir juntos con `targetId`
   * (una empresa deduplicada tiene varios `empresa_id`). El control está
   * «siguiendo» si lo está cualquiera de ellos.
   */
  equivalentes?: readonly string[];
  /** Qué es lo que se sigue, para el `aria-label` («Seguir el órgano X»). */
  etiqueta?: string;
  /**
   * Nombre accesible. Por defecto «Seguir {etiqueta}» / «Dejar de seguir
   * {etiqueta}». `"visible"` no pone `aria-label` y deja que el nombre sea el
   * texto del botón (sólo tiene sentido con `variante="texto"`).
   */
  nombreAccesible?: { seguir: string; dejar: string } | "visible";
  /** Texto visible en la variante `texto`. Por defecto «Seguir» / «Siguiendo». */
  textos?: { seguir: string; siguiendo: string };
  kind?: FollowKind;
  /** Por defecto estrella para expedientes y empresas, campana para el resto. */
  icono?: IconoSeguir;
  /** Se llama tras alternar, con el estado nuevo (p. ej. para un toast con deshacer). */
  onAlternar?: (ahoraSigue: boolean) => void;
}

function iconoPorDefecto(tipo: TargetType): IconoSeguir {
  return tipo === "licitacion" || tipo === "empresa" ? "estrella" : "campana";
}

export function SeguirBoton({
  targetType,
  targetId,
  equivalentes,
  etiqueta,
  nombreAccesible,
  textos,
  kind = "seguir",
  icono,
  onAlternar,
  ...control
}: SeguirBotonProps) {
  const objetivo = React.useMemo(
    () => (equivalentes && equivalentes.length > 0 ? equivalentes : [targetId]),
    [equivalentes, targetId],
  );
  // El objetivo viaja porque la fuente de órganos (cuentas) pregunta por él
  // en vez de listar; las demás lo ignoran.
  const seguimiento = useSeguimiento(targetType, kind, objetivo);

  const sigue = seguimiento.sigue(objetivo);
  const nombre = etiqueta ?? targetId;
  const aria =
    nombreAccesible === "visible"
      ? undefined
      : nombreAccesible
        ? sigue
          ? nombreAccesible.dejar
          : nombreAccesible.seguir
        : sigue
          ? `Dejar de seguir ${nombre}`
          : `Seguir ${nombre}`;

  return (
    <ControlSeguir
      {...control}
      sigue={sigue}
      cargando={seguimiento.isLoading}
      enVuelo={seguimiento.enVuelo}
      icono={icono ?? iconoPorDefecto(targetType)}
      texto={sigue ? (textos?.siguiendo ?? "Siguiendo") : (textos?.seguir ?? "Seguir")}
      nombreAccesible={aria}
      onAlternar={() => {
        const ahora = seguimiento.alternar(objetivo);
        onAlternar?.(ahora);
      }}
    />
  );
}
