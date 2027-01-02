"use client";

import { BajasComparables, TOPE_BAJA, bajaPct, entreBajas } from "@/components/bajas-comparables";
import { BarraIntervalo } from "@/components/console/dibujos";
import { SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { Badge } from "@/components/ui/badge";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { usePrediccionBaja } from "@/hooks/use-prediccion-baja";
import { usePriceScenarios } from "@/hooks/use-price-scenarios";
import type { Schemas } from "@/lib/api-types";
import { formatCurrency, formatDate, formatPercent } from "@/lib/utils";

type PrediccionBajaLote = Schemas["PrediccionBajaLote"];

/** Una baja medida, con su decimal; las estimadas van en puntos enteros (`bajaPct`). */
const pct = (v: number) => formatPercent(v * 100);

/**
 * A partir de aquí el intervalo no orienta. El de todo el mercado mide 39 puntos
 * (12.432 contratos, 2027-01-02): uno de 30 o más dice casi lo mismo que no saber
 * nada de este contrato.
 */
const ANCHO_QUE_NO_ORIENTA = 0.3;

export const orienta = (p10: number, p90: number) => p90 - p10 < ANCHO_QUE_NO_ORIENTA;

/** Lo estimado para cada lote, que es sobre lo que se puja. */
function DesgloseLotes({ lotes }: { lotes: PrediccionBajaLote[] }) {
  return (
    <div className="space-y-1 pt-2">
      <h4 className="text-tf-meta text-muted-foreground font-semibold">Por lote</h4>
      <ul className="text-tf-meta space-y-0.5">
        {lotes.map((l) => (
          <li key={l.lote_id} className="flex flex-wrap items-baseline gap-x-2">
            <span className="font-medium">Lote {l.lote_numero}</span>
            {l.p50_fiable && <span className="font-semibold">{bajaPct(l.p50)}</span>}
            <span className="text-muted-foreground">
              {orienta(l.p10, l.p90)
                ? entreBajas(l.p10, l.p90)
                : `${entreBajas(l.p10, l.p90)}, demasiado ancho para orientar`}
            </span>
            {l.prob_sin_baja != null && (
              <span className="text-muted-foreground">· sin baja {bajaPct(l.prob_sin_baja)}</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A cuánto se adjudicó, y qué habíamos estimado antes. Sin adjudicar no pinta nada. */
export function BajaReal({ licitacionId }: { licitacionId: string }) {
  const { data } = usePrediccionBaja(licitacionId);
  if (data?.baja_real == null) return null;
  const { baja_real: real, p10, p50, p90 } = data;
  const conEstimacion = p10 != null && p50 != null && p90 != null;
  const delta = conEstimacion && data.p50_fiable ? real - p50 : null;
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5">
        <h3 className="text-tf-meta text-muted-foreground font-semibold">
          Baja {delta != null ? "estimada vs. real" : "real"}
        </h3>
        <GlosarioHint termino="baja" />
      </div>
      <div className="text-tf-body flex flex-wrap items-center gap-x-4 gap-y-1">
        {delta != null && (
          <span>
            Estimada <span className="font-semibold">{pct(p50!)}</span>
          </span>
        )}
        <span>
          Real <span className="font-semibold">{pct(real)}</span>
        </span>
        {delta != null && (
          <Badge variant="outline" className="tf-tnum">
            {delta >= 0 ? "+" : ""}
            {pct(delta)} vs. estimado
          </Badge>
        )}
      </div>
      {data.importe_adjudicado != null && (
        <p className="text-tf-meta text-muted-foreground">
          Importe adjudicado: {formatCurrency(data.importe_adjudicado)}
        </p>
      )}
      {delta == null && (
        <p className="text-tf-meta text-muted-foreground">
          {conEstimacion
            ? `Antes de adjudicarse lo estimábamos ${entreBajas(p10, p90)}.`
            : "Sin estimación del modelo previa a la adjudicación."}
        </p>
      )}
      {data.lotes && data.lotes.length > 0 && <DesgloseLotes lotes={data.lotes} />}
    </div>
  );
}

/**
 * El intervalo estimado para este contrato, que va después de lo que consta. La
 * mediana solo aparece como cifra cuando la API dice que el modelo mejora de
 * verdad a la de su segmento (`p50_fiable`), y un intervalo que no orienta se
 * dice en vez de dibujarse.
 */
export function IntervaloBaja({ licitacionId }: { licitacionId: string }) {
  // 404 = sin predicción y sin adjudicación registrada: no se reintenta.
  const { data } = usePrediccionBaja(licitacionId);
  if (!data || data.baja_real != null || data.p10 == null || data.p50 == null || data.p90 == null) return null;
  const { p10, p50, p90 } = data;
  const util = orienta(p10, p90);

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <h3 className="text-tf-meta text-muted-foreground font-semibold">
          {data.p50_fiable ? "Baja esperada" : "Nuestra estimación"}
        </h3>
        <Badge variant="outline" size="sm">
          {data.serving === "modelo" ? "Estimación" : "Estimación histórica"}
        </Badge>
      </div>
      {data.p50_fiable && <p className="text-tf-body font-semibold">{bajaPct(p50)}</p>}
      {util ? (
        <>
          <p className="text-tf-body">
            Lo normal aquí: <span className="font-semibold">{entreBajas(p10, p90)}</span>.
          </p>
          <BarraIntervalo desde={p10} hasta={p90} mediana={data.p50_fiable ? p50 : undefined} tope={TOPE_BAJA} />
          <p aria-hidden="true" className="tf-tnum text-tf-micro text-muted-foreground flex justify-between">
            <span>0%</span>
            <span>{bajaPct(TOPE_BAJA)}</span>
          </p>
        </>
      ) : (
        <p className="text-tf-body">
          Nos sale {entreBajas(p10, p90)}, demasiado ancho para orientar un precio. Guíate por los contratos parecidos.
        </p>
      )}
      {data.prob_sin_baja != null && (
        <p className="text-tf-body">
          Adjudicar sin baja <span className="font-semibold">{bajaPct(data.prob_sin_baja)}</span>
          <span className="text-muted-foreground"> · suele pasar cuando solo se presenta una oferta</span>
        </p>
      )}
      <p className="text-tf-meta text-muted-foreground">
        {data.computed_at ? `Calculado el ${formatDate(data.computed_at)}` : "Calculado"} para que 8 de cada 10
        contratos caigan dentro. Describe el mercado, no recomienda una puja.
      </p>
      {data.lotes && data.lotes.length > 0 && <DesgloseLotes lotes={data.lotes} />}
    </div>
  );
}

/**
 * A qué precio ir, igual en el panel y en la ficha completa. Delante lo que es un
 * hecho: la baja real si ya se adjudicó, a cuánto bajaron los parecidos y los puntos
 * que da cada baja con la fórmula del pliego. La estimación, al final.
 */
export function FichaPrecio({ licitacionId }: { licitacionId: string }) {
  const { data: parecidos } = usePriceScenarios(licitacionId);
  return (
    <div className="space-y-6">
      <BajaReal licitacionId={licitacionId} />
      <BajasComparables licitacionId={licitacionId} />
      <SimuladorPuntuacion licitacionId={licitacionId} parecidos={parecidos} />
      <IntervaloBaja licitacionId={licitacionId} />
    </div>
  );
}
