"use client";

import * as React from "react";
import { BarraIntervalo } from "@/components/console/dibujos";
import { PanelEmpty, PanelError, PanelLoading, SectionTitle } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Button } from "@/components/ui/button";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { usePriceScenarios } from "@/hooks/use-price-scenarios";
import type { PriceScenariosResult } from "@/lib/api-types";
import { adjudicacionesDeCohorte, criteriosDeCohorte } from "@/lib/cohorte-precio";
import { formatCurrency, formatDate, formatNumber, formatPercent } from "@/lib/utils";

/** El bloque, para llegar a él desde la cifra de la cabecera. */
export const ANCLA_COMPARABLES = "bajas-parecidas";

/** Dónde acaba la barra de la baja: por encima del 50 % es excepcional. */
export const TOPE_BAJA = 0.5;

/** Una baja en tanto por uno, en puntos enteros: un percentil no da para decimales. */
export const bajaPct = (fraccion: number) => formatPercent(fraccion * 100, 0);

/** «entre el 4% y el 25%»; si los dos redondean igual, «en torno al 4%». */
export function entreBajas(desde: number, hasta: number): string {
  const [a, b] = [bajaPct(desde), bajaPct(hasta)];
  return a === b ? `en torno al ${a}` : `entre el ${a} y el ${b}`;
}

/** Las adjudicaciones con las que se ha comparado, para abrirlas una a una. */
export function ListaComparables({ datos }: { datos: PriceScenariosResult }) {
  const [abierta, setAbierta] = React.useState(false);
  const id = React.useId();
  const lista = datos.comparables ?? [];
  const total = datos.distribution?.n ?? 0;
  if (lista.length === 0) return null;
  return (
    <div>
      <Button
        type="button"
        variant="link"
        size="sm"
        className="h-auto min-h-6 px-0"
        aria-expanded={abierta}
        aria-controls={id}
        onClick={() => setAbierta((valor) => !valor)}
      >
        {abierta
          ? "Ocultar las adjudicaciones"
          : lista.length < total
            ? `Ver las ${lista.length} más recientes`
            : total === 1
              ? "Ver la adjudicación"
              : `Ver las ${formatNumber(total)} adjudicaciones`}
      </Button>
      <ul id={id} hidden={!abierta} className="divide-divider mt-1 divide-y">
        {lista.map((uno) => (
          <li
            key={`${uno.licitacion_id}-${uno.lote_numero ?? ""}`}
            className="flex items-baseline justify-between gap-3 py-2"
          >
            <div className="min-w-0">
              <EnlaceFicha
                idExterno={uno.licitacion_id}
                className="text-tf-body hover:text-primary font-medium text-pretty"
              >
                {uno.titulo || uno.licitacion_id}
              </EnlaceFicha>
              <p className="text-tf-meta text-muted-foreground">
                {[
                  uno.lote_numero ? `Lote ${uno.lote_numero}` : null,
                  uno.organo_contratacion,
                  `${formatCurrency(uno.presupuesto_eur)} sin IVA`,
                  uno.fecha_adjudicacion ? `adjudicado el ${formatDate(uno.fecha_adjudicacion)}` : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
            <p className="tf-tnum text-tf-body flex-none font-semibold">
              <span className="sr-only">Baja del </span>
              {bajaPct(uno.discount)}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * A qué baja se adjudicaron los contratos más parecidos: lo que pasó, no una
 * previsión. La horquilla es la mitad central, y los contratos se pueden abrir.
 */
export function BajasComparables({ licitacionId }: { licitacionId: string }) {
  const id = React.useId();
  const { data, isPending, error, refetch } = usePriceScenarios(licitacionId);
  const reparto = data?.distribution;
  const suficientes = data != null && data.sample_quality !== "insuficiente";
  const cuantas = adjudicacionesDeCohorte(reparto?.n ?? 0, data?.cohort);

  return (
    <section
      id={ANCLA_COMPARABLES}
      aria-labelledby={id}
      tabIndex={-1}
      className="scroll-mt-16 space-y-2 focus-visible:outline-none"
    >
      <div className="flex items-center gap-1.5">
        <SectionTitle as="h3" id={id} className="mb-0">
          Bajas en contratos parecidos
        </SectionTitle>
        <GlosarioHint termino="baja" />
      </div>
      {isPending ? (
        <PanelLoading height={84} />
      ) : error || !data ? (
        <PanelError
          variant="inline"
          className="py-0"
          title="No se pudieron cargar los contratos parecidos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : !reparto ? (
        <PanelEmpty
          size="linea"
          title="Sin contratos con los que comparar"
          hint={
            data.tender_amount_base === "sin_iva"
              ? "No consta ninguno adjudicado en los dos últimos años."
              : "No consta el presupuesto sin IVA, que es con lo que se comparan las bajas."
          }
        />
      ) : (
        <>
          {suficientes && bajaPct(reparto.p75_discount) === "0%" ? (
            <p className="text-tf-body">
              De {cuantas}, al menos tres de cada cuatro se hicieron{" "}
              <span className="font-semibold">{reparto.p75_discount > 0 ? "casi sin baja" : "sin baja"}</span>.
            </p>
          ) : suficientes ? (
            <>
              <p className="text-tf-body">
                La mitad de {cuantas} bajó el precio{" "}
                <span className="font-semibold">{entreBajas(reparto.p25_discount, reparto.p75_discount)}</span>.
              </p>
              <BarraIntervalo
                desde={reparto.p25_discount}
                hasta={reparto.p75_discount}
                mediana={reparto.p50_discount}
                tope={TOPE_BAJA}
              />
              <p aria-hidden="true" className="tf-tnum text-tf-micro text-muted-foreground flex justify-between">
                <span>0%</span>
                <span>{bajaPct(TOPE_BAJA)}</span>
              </p>
            </>
          ) : (
            <p className="text-tf-body">Solo hay {cuantas}: pocas para dar una horquilla.</p>
          )}
          <p className="text-tf-meta text-muted-foreground">
            De los dos últimos años. Criterio: {criteriosDeCohorte(data.cohort).join(" · ")}.
          </p>
          <ListaComparables datos={data} />
        </>
      )}
    </section>
  );
}
