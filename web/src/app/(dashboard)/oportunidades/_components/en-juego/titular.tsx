"use client";

import Link from "next/link";
import { ArrowRight, RadioTower } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { fraseDeDecision, type EnJuego } from "../../_lib/en-juego";
import { CifraBanda, CifrasBanda, FraseBanda } from "../banda";

export function Titular({
  enJuego,
  plazo,
  onDecidir,
  onReintentar,
}: {
  /** `null` cuando las métricas no han llegado: sin ellas no se afirma ninguna cuenta. */
  enJuego: EnJuego | null;
  plazo: string | null;
  onDecidir: () => void;
  onReintentar: () => void;
}) {
  if (!enJuego)
    return (
      <div role="alert" className="space-y-2">
        <p className="font-display text-tf-title font-semibold">No se pudieron cargar las cifras</p>
        <Button type="button" variant="outline" size="sm" onClick={onReintentar}>
          Reintentar
        </Button>
      </div>
    );
  const { abiertas, esperan } = enJuego;
  return (
    <div className="max-w-2xl">
      <FraseBanda
        primera={abiertas ? `${formatNumber(abiertas)} en juego.` : "Nada en juego."}
        segunda={abiertas ? fraseDeDecision(esperan) : null}
        espera={esperan > 0}
      />
      {/* En una fila: debajo, el botón caería sobre el río cuando viene ancho. */}
      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-3 xl:flex-nowrap">
        {esperan ? (
          <Button type="button" className="flex-none max-md:h-11" onClick={onDecidir}>
            Decidir
            <ArrowRight aria-hidden="true" />
          </Button>
        ) : abiertas ? null : (
          <Link href="/radar" className={cn(buttonVariants(), "flex-none max-md:h-11")}>
            <RadioTower aria-hidden="true" />
            Ir al Radar
          </Link>
        )}
        {plazo ? (
          <p className="text-tf-lede line-clamp-2 font-normal max-xl:order-first max-xl:line-clamp-3 max-xl:basis-full">
            {plazo}
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** Lo que suman las abiertas, sin ponderar y ponderado, y cuánto se queda fuera por no tener importe. */
export function Cifras({
  enJuego,
  metrics,
  className,
}: {
  enJuego: EnJuego;
  metrics: PursuitMetrics;
  className?: string;
}) {
  if (!enJuego.abiertas) return null;
  const sinImporte = enJuego.fases.reduce((suma, fase) => suma + fase.sinImporte, 0);
  return (
    <div className={className}>
      <CifrasBanda>
        <CifraBanda
          rotulo="en juego"
          // Si ninguna lo publica, la suma no es cero: no se sabe.
          valor={formatCompactCurrency(sinImporte === enJuego.abiertas ? null : enJuego.importe)}
          detalle="Presupuesto sin IVA de las abiertas"
        />
        <CifraBanda
          rotulo="ponderado"
          valor={formatCompactCurrency(metrics.pipeline_value_eur)}
          detalle="Oferta o presupuesto sin IVA, por la probabilidad de cada fase"
        />
      </CifrasBanda>
      {sinImporte > 0 ? (
        <p className="text-tf-meta text-muted-foreground mt-1 xl:text-right">
          {formatNumber(sinImporte)} sin importe comparable, sin sumar
        </p>
      ) : null}
    </div>
  );
}
