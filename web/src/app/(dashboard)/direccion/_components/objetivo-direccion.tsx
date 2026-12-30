"use client";

/**
 * El objetivo del año: lo ganado, lo que se prevé y lo que falta.
 *
 * Las cifras del periodo dicen si vamos mejor o peor que hace un año; esto dice
 * si llegamos a donde dijimos. Es del año natural y no del periodo elegido: un
 * objetivo anual contado sobre «90 días» no se podría leer. Todo viene del
 * backend (`services/direccion_prevision.py`); aquí sólo se dibuja la barra.
 *
 * Se fija aquí mismo, al lado de la cifra que se compara con él. Lo puede
 * cambiar quien puede ver Dirección (owner y admin, que impone la API).
 */
import * as React from "react";
import dynamic from "next/dynamic";

import { BarraTramos } from "@/components/console/dibujos";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api-types";
import { formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";

// El formulario sólo hace falta al editar: no pesa en la primera pantalla.
const FormularioObjetivo = dynamic(() => import("./formulario-objetivo").then((modulo) => modulo.FormularioObjetivo), {
  ssr: false,
  loading: () => <Skeleton className="h-16 w-full max-w-sm" />,
});

type Objetivo = Schemas["ObjetivoAnual"];

function Frase({ objetivo }: { objetivo: Objetivo }) {
  const sinImporte = objetivo.ganadas_sin_importe;
  return (
    <p className="text-tf-body text-muted-foreground mt-3 max-w-[70ch]">
      {objetivo.objetivo_eur == null
        ? null
        : objetivo.falta_eur === 0
          ? "Objetivo cumplido. "
          : `Faltan ${formatCompactCurrency(objetivo.falta_eur ?? 0)}. `}
      {objetivo.previsto_eur > 0
        ? `El pipeline abierto aporta ${formatCompactCurrency(objetivo.previsto_eur)} ponderados que deberían adjudicarse este año.`
        : "El pipeline abierto no tiene nada que deba adjudicarse este año."}
      {sinImporte > 0
        ? ` ${formatNumber(sinImporte)} ${sinImporte === 1 ? "ganada no tiene" : "ganadas no tienen"} importe registrado y no ${sinImporte === 1 ? "suma" : "suman"}.`
        : null}
    </p>
  );
}

export function ObjetivoDireccion({
  objetivo,
  organizationId,
  sinOportunidades = false,
}: {
  objetivo: Objetivo;
  organizationId: number;
  /** Sin ninguna oportunidad no hay cifra que enseñar, y el primer paso es otro. */
  sinOportunidades?: boolean;
}) {
  const [editando, setEditando] = React.useState(false);
  const boton = React.useRef<HTMLButtonElement>(null);
  const meta = objetivo.objetivo_eur;
  const ganado = meta ? Math.min(100, (objetivo.ganado_eur / meta) * 100) : 0;
  const previsto = meta ? Math.min(100 - ganado, (objetivo.previsto_eur / meta) * 100) : 0;
  return (
    <Panel>
      <PanelTitle
        as="h2"
        title={`Objetivo de ${objetivo.anio}`}
        // Sin oportunidades no hay selector de periodo del que distinguirse.
        hint={sinOportunidades ? undefined : "Año natural, no depende del periodo"}
      />
      {sinOportunidades && meta == null ? (
        <p className="text-tf-body">Fija cuánto quieres ganar este año y aquí verás cuánto llevas y cuánto falta.</p>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <p className="tf-tnum text-tf-body">
              <span className="font-display text-tf-display font-semibold">{formatCurrency(objetivo.ganado_eur)}</span>
              <span className="text-muted-foreground">
                {meta != null ? ` ganados de ${formatCurrency(meta)}` : " ganados este año"}
              </span>
            </p>
            {meta != null && objetivo.pct != null ? (
              <p className="font-display tf-tnum text-tf-title font-semibold">{Math.round(objetivo.pct * 100)} %</p>
            ) : null}
          </div>
          {meta != null ? (
            <BarraTramos
              className="mt-3 h-3"
              tramos={[
                { clave: "ganado", pct: ganado, color: "hsl(var(--success))" },
                { clave: "previsto", pct: previsto, color: "hsl(var(--primary) / 0.35)" },
              ]}
            />
          ) : null}
          <Frase objetivo={objetivo} />
        </>
      )}
      <Button
        ref={boton}
        // Sin objetivo, fijarlo es lo que toca hacer aquí; con él, se cambia muy poco.
        variant={meta == null && !sinOportunidades ? "default" : "outline"}
        size="sm"
        className="mt-4"
        aria-expanded={editando}
        onClick={() => setEditando((abierto) => !abierto)}
      >
        {meta != null ? "Cambiar el objetivo" : "Fijar el objetivo del año"}
      </Button>
      {editando ? (
        <FormularioObjetivo
          organizationId={organizationId}
          anio={objetivo.anio}
          actual={meta ?? null}
          onCerrar={() => {
            setEditando(false);
            boton.current?.focus();
          }}
        />
      ) : null}
    </Panel>
  );
}
