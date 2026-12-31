"use client";

import Link from "next/link";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { medidas } from "@/lib/medidas";
import { etiquetaEtapa, ordenarEtapas } from "@/lib/pipeline-ponderado";
import { formatCompactCurrency } from "@/lib/utils";
import { enlaceDetalle, PERIODO_DIRECCION } from "../../../direccion/_lib/capas";
import type { Metodo } from "../../_hooks/use-metodo";
import { ENLACE } from "../personas/ficha-persona";
import { CampoEntero, MasMenos } from "./mas-menos";

/** Más arriba, el número se saldría del vaso: se queda dentro del agua. */
const CABE_ENCIMA = 80;

/** Un vaso por fase, lleno hasta lo que se cuenta como propio. */
export function Fases({ metodo }: { metodo: Metodo }) {
  const { fases, deSerie, metricas, canManage } = metodo;
  const porFase = metricas.data?.pipeline_por_etapa;
  const valores = fases.valor;
  if (!valores) return <Skeleton className="h-80 w-full" />;
  const distintas = Object.keys(deSerie).some((fase) => valores[fase] !== deSerie[fase]);
  return (
    <section aria-labelledby="metodo-fases">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        <h3 id="metodo-fases" className="font-display text-tf-title font-semibold">
          Cuánto te crees cada fase
        </h3>
        <p className="text-tf-body text-muted-foreground">De cada 100 € en esa fase, cuántos cuentas como tuyos.</p>
      </div>
      <ul className="mt-4 md:grid md:auto-cols-fr md:grid-flow-col md:gap-6 xl:gap-8">
        {ordenarEtapas(Object.keys(deSerie)).map((fase) => {
          const pct = valores[fase] ?? 0;
          const importe = porFase?.[fase];
          const nombre = etiquetaEtapa(fase);
          return (
            <li
              key={fase}
              className="text-tf-body flex items-center gap-3 border-t py-2.5 md:flex-col md:border-t-0 md:py-0"
            >
              <span
                aria-hidden="true"
                className="border-rail bg-card dark:border-muted-foreground relative block h-16 w-18 flex-none overflow-hidden rounded-b-xl border-3 border-t-0 md:h-40 md:w-full md:border-4 md:border-t-0"
              >
                <span
                  className="bg-estrato-4 dark:bg-primary-ramp-3 absolute inset-0 transition-[translate] duration-200 motion-reduce:transition-none"
                  ref={medidas({ translate: `0 ${100 - pct}%` })}
                />
                <span
                  className="absolute inset-0 transition-[translate] duration-200 motion-reduce:transition-none max-md:hidden"
                  ref={medidas({ translate: `0 ${-Math.min(pct, CABE_ENCIMA)}%` })}
                >
                  <span className="font-display text-tf-title tf-tnum absolute inset-x-0 bottom-1.5 text-center font-semibold">
                    {pct} %
                  </span>
                </span>
              </span>
              <span className="min-w-0 flex-1 md:text-center">
                <strong className="block font-semibold">{nombre}</strong>{" "}
                <span className="text-muted-foreground tf-tnum">
                  {importe
                    ? `${formatCompactCurrency((importe * pct) / 100)} de ${formatCompactCurrency(importe)}`
                    : porFase
                      ? "Ahora, sin importes"
                      : null}
                </span>
                {canManage ? null : <span className="block md:sr-only"> {pct} %</span>}
              </span>
              {canManage ? (
                <MasMenos
                  nombre={nombre}
                  valor={pct}
                  paso={5}
                  max={100}
                  onCambiar={(nuevo) => fases.cambiar({ ...valores, [fase]: nuevo })}
                >
                  <CampoEntero
                    nombre={`${nombre}, por ciento`}
                    valor={pct}
                    max={100}
                    onCambiar={(nuevo) => fases.cambiar({ ...valores, [fase]: nuevo ?? 0 })}
                  />
                </MasMenos>
              ) : null}
            </li>
          );
        })}
      </ul>
      {metricas.isError && !porFase ? (
        <PanelError
          variant="inline"
          title="No se pudo leer cuánto hay en cada fase"
          error={metricas.error}
          onRetry={() => void metricas.refetch()}
        />
      ) : null}
      <div className="text-tf-body mt-6 flex flex-wrap items-center gap-x-6 gap-y-2">
        {canManage ? (
          <p>
            ¿Dudas? En Dirección puedes{" "}
            <Link href={enlaceDetalle("previsto", PERIODO_DIRECCION)} className={ENLACE}>
              usar lo que te ha pasado de verdad
            </Link>
            .
          </p>
        ) : null}
        {canManage && distintas ? (
          <Button type="button" variant="ghost" size="sm" onClick={() => fases.cambiar({ ...deSerie })}>
            Volver a los de serie
          </Button>
        ) : null}
      </div>
    </section>
  );
}
