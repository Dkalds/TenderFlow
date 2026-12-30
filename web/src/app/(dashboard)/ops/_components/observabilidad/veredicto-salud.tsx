"use client";

/**
 * La cabecera de la vista: qué dice la API de sí misma y qué versión corre.
 *
 * Es el único sitio de la vista que da el veredicto. Había tres más —una fila
 * con un punto de color, la hora repetida y el icono de la tarjeta de abajo— y
 * los cuatro leían «hay respuesta» como «todo va bien».
 *
 * Los componentes que lo sostienen van en la misma hoja, debajo: si uno se
 * desalinea, la frase de la cabecera lo nombra.
 *
 * El commit que corre es lo primero que se pregunta cuando algo empieza a
 * fallar, y con él se busca el PR. Fuera de un despliegue la API dice
 * `unknown`, y eso se pinta como «sin dato».
 */

import * as React from "react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { ComponenteSalud, EstadoGlobalSalud } from "./health-checks";

const VALOR: Record<EstadoGlobalSalud, string> = {
  ok: "En línea",
  degradado: "Degradada",
  error: "Sin conexión",
  comprobando: "Comprobando…",
};

/** Solo se tinta lo que pide mirar: con todo en orden, la hoja es neutra. */
const TONO: Record<EstadoGlobalSalud, { cabecera?: string; valor?: string }> = {
  ok: {},
  degradado: { cabecera: "bg-warning/10", valor: "text-warning" },
  error: { cabecera: "bg-destructive/10", valor: "text-destructive" },
  comprobando: { valor: "text-muted-foreground" },
};

function pistaEstado(estado: EstadoGlobalSalud, componentes: ComponenteSalud[]): string | undefined {
  if (estado === "ok") return "Todos los servicios responden";
  if (estado === "error") return "La API no responde";
  if (estado === "degradado") {
    const tocados = componentes.filter((c) => c.estado === "aviso" || c.estado === "error");
    return tocados.length ? `Revisa: ${tocados.map((c) => c.nombre).join(", ")}` : "La API se declara degradada";
  }
  return undefined;
}

export interface VeredictoSaludProps {
  estado: EstadoGlobalSalud;
  componentes: ComponenteSalud[];
  /** SHA del commit desplegado, o `unknown` fuera de un despliegue. */
  commit: string | undefined;
  /** La hora del chequeo y el botón de refrescar. */
  acciones: React.ReactNode;
  /** Los componentes que sostienen el veredicto. */
  children?: React.ReactNode;
}

export function VeredictoSalud({ estado, componentes, commit, acciones, children }: VeredictoSaludProps) {
  const sha = commit && commit !== "unknown" ? commit : null;
  const tono = TONO[estado];
  const pista = pistaEstado(estado, componentes);

  return (
    <div className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
      <div className={cn("flex flex-wrap items-end justify-between gap-x-8 gap-y-4 px-4 py-5 md:px-6", tono.cabecera)}>
        <div>
          <p className="text-tf-body text-muted-foreground">Estado de la API</p>
          <p className={cn("font-display text-tf-hero mt-1 leading-none font-semibold", tono.valor)}>{VALOR[estado]}</p>
          {pista ? <p className="text-tf-body mt-2">{pista}</p> : <Skeleton className="mt-2 h-5 w-48" />}
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className="text-tf-meta text-muted-foreground">
            Versión desplegada:{" "}
            {sha ? <span className="text-foreground font-mono">{sha.slice(0, 7)}</span> : "sin dato"}
          </p>
          {acciones}
        </div>
      </div>
      {children}
    </div>
  );
}
