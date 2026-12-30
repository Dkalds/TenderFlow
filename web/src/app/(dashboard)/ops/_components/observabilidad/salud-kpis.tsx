"use client";

/**
 * La cabecera de la vista: qué dice la API de sí misma y qué versión corre.
 *
 * Es el único sitio de la vista que da el veredicto. Había tres más —una fila
 * con un punto de color, la hora repetida y el icono de la tarjeta de abajo— y
 * los cuatro leían «hay respuesta» como «todo va bien».
 *
 * El esquema de la base de datos es un componente más, justo debajo: si se
 * desalinea, la pista de la primera celda lo nombra.
 *
 * El commit que corre es lo primero que se pregunta cuando algo empieza a
 * fallar, y con él se busca el PR. Fuera de un despliegue la API dice
 * `unknown`, y eso se pinta como «sin dato».
 */

import { StatCell, StatStrip } from "@/components/console/panel";
import type { ComponenteSalud, EstadoGlobalSalud } from "./health-checks";

const VALOR: Record<EstadoGlobalSalud, string> = {
  ok: "En línea",
  degradado: "Degradada",
  error: "Sin conexión",
  comprobando: "—",
};

const TONO: Record<EstadoGlobalSalud, "success" | "warning" | "destructive" | undefined> = {
  ok: "success",
  degradado: "warning",
  error: "destructive",
  comprobando: undefined,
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

export interface SaludKpisProps {
  estado: EstadoGlobalSalud;
  componentes: ComponenteSalud[];
  /** SHA del commit desplegado, o `unknown` fuera de un despliegue. */
  commit: string | undefined;
}

export function SaludKpis({ estado, componentes, commit }: SaludKpisProps) {
  const cargando = estado === "comprobando";
  const sha = commit && commit !== "unknown" ? commit : null;

  return (
    <StatStrip columns={2}>
      <StatCell
        label="Estado de la API"
        value={VALOR[estado]}
        hint={pistaEstado(estado, componentes)}
        tono={TONO[estado]}
        loading={cargando}
      />
      <StatCell
        label="Versión desplegada"
        value={sha ? <span className="font-mono">{sha.slice(0, 7)}</span> : "—"}
        hint={sha ? "commit de la API" : "sin dato"}
        loading={cargando}
      />
    </StatStrip>
  );
}
