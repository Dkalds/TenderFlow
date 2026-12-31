"use client";

/**
 * Cuánto ocupa la base, qué tablas la llenan y cuánto han crecido.
 *
 * El crecimiento sale de las fotos que guarda el chequeo una vez al día: hasta
 * que haya una de hace siete o treinta días no se sabe, y se dice.
 */

import { Panel, PanelError, PanelTitle, StatCell, StatStrip } from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { Skeleton } from "@/components/ui/skeleton";
import { EMPTY, formatDate, formatNumber, formatTamano } from "@/lib/utils";
import { useBaseDatos } from "../../_hooks/use-avisos";

const CELDA = "px-3 py-2";
const CIFRA = `${CELDA} tf-tnum text-right whitespace-nowrap`;

function crecimiento(bytes: number | null): string {
  if (bytes === null) return EMPTY;
  if (bytes === 0) return "Igual";
  return `${bytes > 0 ? "+" : "−"}${formatTamano(Math.abs(bytes))}`;
}

const desde = (foto: string | null) => (foto ? `desde el ${formatDate(foto)}` : "sin dato aún");

export function BaseDatosCard() {
  const { data, isLoading, error, refetch } = useBaseDatos();

  return (
    <Panel>
      <PanelTitle title="Base de datos" as="h2" hint="Las tablas que más ocupan, con sus índices" />
      {isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : !data ? (
        <PanelError variant="inline" title="No se pudo medir la base" error={error} onRetry={() => void refetch()} />
      ) : (
        <>
          <StatStrip columns={3} sinMarco className="border-divider mb-3 border-y">
            <StatCell label="Ocupa ahora" value={formatTamano(data.total)} />
            <StatCell label="En una semana" value={crecimiento(data.crece_7d)} hint={desde(data.foto_7d)} />
            <StatCell label="En un mes" value={crecimiento(data.crece_30d)} hint={desde(data.foto_30d)} />
          </StatStrip>
          <TablaDensa
            rotulo="Tablas mayores de la base"
            columnas={["Tabla", "Ocupa", "Filas (aprox.)", "En una semana", "En un mes"]}
            derecha={["Ocupa", "Filas (aprox.)", "En una semana", "En un mes"]}
            className="min-w-[640px] [&_:is(td,th):first-child]:pl-0 [&_thead]:border-t-0"
          >
            {data.tablas.map((tabla) => (
              <tr key={tabla.nombre} className="border-divider border-b last:border-0">
                <td className={`${CELDA} font-mono`}>{tabla.nombre}</td>
                <td className={CIFRA}>{formatTamano(tabla.bytes)}</td>
                <td className={CIFRA}>{formatNumber(tabla.filas)}</td>
                <td className={CIFRA}>{crecimiento(tabla.crece_7d)}</td>
                <td className={CIFRA}>{crecimiento(tabla.crece_30d)}</td>
              </tr>
            ))}
          </TablaDensa>
        </>
      )}
    </Panel>
  );
}
