"use client";

/** Del resumen de una empresa, su actividad por meses y lo que llega con petición propia. */

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useBatallasContraMi } from "@/hooks/use-empresa-competencia";
import { medidas } from "@/lib/medidas";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatMonth, formatNumber } from "@/lib/utils";

import { useVencimientos } from "../../_hooks/use-vencimientos";
import { fraseContraTi, fraseVencimientos } from "../../_lib/resumen-empresa";
import { Apartado } from "./piezas";

/** Ventana de los cruces: el defecto del backend. */
const MESES_CONTRA_TI = 24;

export function Actividad({ meses, actividad }: { meses: readonly { mes: string }[]; actividad: readonly number[] }) {
  const mayor = Math.max(0, ...actividad);
  if (!mayor || meses.length < 2 || actividad.length !== meses.length) return null;
  const dicho = meses.map((m, i) => `${formatMonth(m.mes, true)}, ${actividad[i]}`).join("; ");
  return (
    <Apartado titulo="Actividad" nota={`hasta ${formatNumber(mayor)} en un mes`}>
      <div role="img" aria-label={`Contratos por mes: ${dicho}`} className="flex gap-1">
        {meses.map(({ mes }, i) => (
          <div key={mes} className="flex-1 text-center">
            <div className="flex h-9 items-end">
              <div
                ref={medidas({ height: actividad[i] ? `${Math.max((actividad[i] / mayor) * 100, 12)}%` : "2px" })}
                className={cn("w-full rounded-t-sm", actividad[i] ? "bg-primary" : "bg-border")}
              />
            </div>
            <span className="text-tf-micro text-muted-foreground uppercase">{formatMonth(mes).charAt(0)}</span>
          </div>
        ))}
      </div>
    </Apartado>
  );
}

export function SeLeAcaba({ ids, tecnologia }: { ids: number[]; tecnologia: string | undefined }) {
  const { data, isError, refetch } = useVencimientos(tecnologia, ids);
  return (
    <Apartado titulo="Se le acaba en 12 meses">
      {data ? (
        fraseVencimientos(data, nombreCortoOrgano)
      ) : isError ? (
        <NoCargado onReintentar={() => void refetch()} />
      ) : (
        <Skeleton className="mt-1 h-4 w-full" />
      )}
    </Apartado>
  );
}

export function ContraTi({ ids }: { ids: number[] }) {
  const { data, isError, refetch } = useBatallasContraMi(String(ids[0]), MESES_CONTRA_TI, ids);
  return (
    <Apartado titulo="Contra ti">
      {data ? (
        <>
          {fraseContraTi(data)}
          {data.n > 0 && data.sin_nif_propio ? (
            <span className="text-tf-meta text-muted-foreground block">
              Sin el NIF de tu organización solo se sabe que perdiste, no quién ganó.
            </span>
          ) : null}
        </>
      ) : isError ? (
        <NoCargado onReintentar={() => void refetch()} />
      ) : (
        <Skeleton className="mt-1 h-4 w-full" />
      )}
    </Apartado>
  );
}

export function NoCargado({ onReintentar }: { onReintentar: () => void }) {
  return (
    <p role="alert" className="flex flex-wrap items-center gap-x-2">
      No se pudo cargar.
      <Button variant="link" className="h-11 px-0 md:h-6" onClick={onReintentar}>
        Reintentar
      </Button>
    </p>
  );
}
