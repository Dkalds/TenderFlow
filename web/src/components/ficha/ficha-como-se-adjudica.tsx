"use client";

import * as React from "react";
import { SectionTitle } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { useCondicionesOficiales, type CondicionesOficiales } from "@/hooks/use-condiciones-oficiales";
import { getSeriesTextClass } from "@/lib/chart-colors";
import { cn, formatPercent } from "@/lib/utils";
import { useLecturaDelPliego } from "./use-lectura-del-pliego";

/** El ámbito que se resume: el del expediente o, si solo los hay por lote, el primer lote. */
function ambitoDelReparto(datos: CondicionesOficiales | undefined) {
  const ambitos = datos?.ambitos ?? [];
  return ambitos.find((a) => a.lote_numero == null) ?? ambitos[0];
}

/**
 * Los criterios raíz del expediente que traen su peso sobre 100. Sin ninguno
 * así no hay reparto que dibujar: un peso en una escala que nadie publicó no
 * se convierte a porcentaje aquí (lo explica `condiciones-oficiales.tsx`).
 */
function criteriosConPeso(datos: CondicionesOficiales | undefined) {
  return (ambitoDelReparto(datos)?.criterios ?? []).filter(
    (c): c is typeof c & { peso_pct: number } => c.padre_orden == null && c.peso_pct != null,
  );
}

/**
 * «Cómo se adjudica»: el reparto de los criterios en una barra. Es un resumen
 * de `FichaRequisitos`, no otra fuente: comparte sus consultas, así que no
 * cuesta una petición más. Sin pesos que dibujar dice por qué, para que el
 * hueco no parezca un fallo de esta ficha. Los pesos extraídos del pliego no se
 * dibujan: pueden mezclar lotes y contratos basados, y entonces no suman 100.
 */
export function FichaComoSeAdjudica({ licitacionId, className }: { licitacionId: string; className?: string }) {
  const id = React.useId();
  const { data, isLoading } = useCondicionesOficiales(licitacionId);
  const pliego = useLecturaDelPliego(licitacionId);
  const criterios = criteriosConPeso(data);
  const lote = ambitoDelReparto(data)?.lote_numero;
  const marco = cn("rounded-xl border border-divider px-3.5 py-3", className);
  if (criterios.length === 0) {
    const publicados = (data?.ambitos ?? []).some((a) => (a.criterios ?? []).length > 0);
    return (
      <section aria-labelledby={id} className={marco}>
        <SectionTitle as="h3" id={id}>
          Cómo se adjudica
        </SectionTitle>
        {isLoading || (data != null && !publicados && pliego.isLoading) ? (
          <Skeleton className="h-5 w-2/3" />
        ) : (
          <p className="text-tf-body text-muted-foreground text-pretty">
            {!data
              ? "No se pudo leer la publicación oficial."
              : publicados
                ? "El anuncio trae los criterios sin un peso sobre 100. Están en Requisitos."
                : (pliego.hechos?.award_criteria ?? []).length > 0
                  ? "Sin criterios del anuncio. Los extraídos del pliego están en Requisitos."
                  : pliego.falta}
          </p>
        )}
      </section>
    );
  }
  // La barra es un SVG con anchos en atributos y no `div`s con estilo en
  // línea: los pesos son valores calculados, y un estilo en línea pintado en
  // servidor lo bloquea la CSP, que no lleva `'unsafe-inline'` en `style-src`
  // (C2.8, `scripts/check_inline_styles.py`).
  const total = criterios.reduce((suma, c) => suma + c.peso_pct, 0);
  const tramos = criterios.map((criterio, i) => ({
    orden: criterio.orden,
    x: (criterios.slice(0, i).reduce((suma, c) => suma + c.peso_pct, 0) / total) * 100,
    ancho: (criterio.peso_pct / total) * 100,
  }));
  return (
    <section aria-labelledby={id} className={marco}>
      <SectionTitle as="h3" id={id}>
        {lote == null ? "Cómo se adjudica" : `Cómo se adjudica el lote ${lote}`}
      </SectionTitle>
      <div aria-hidden="true" className="mb-2.5 h-2 overflow-hidden rounded-full">
        <svg viewBox="0 0 100 2" preserveAspectRatio="none" className="block h-full w-full">
          {tramos.map((tramo, i) => (
            <rect
              key={tramo.orden}
              x={tramo.x}
              y={0}
              // Medio punto de hueco entre tramos, salvo tras el último.
              width={Math.max(tramo.ancho - (i < tramos.length - 1 ? 0.5 : 0), 0)}
              height={2}
              fill="currentColor"
              className={getSeriesTextClass(i)}
            />
          ))}
        </svg>
      </div>
      <ul className="flex flex-col gap-1">
        {criterios.map((criterio, i) => (
          <li key={criterio.orden} className="flex items-baseline gap-2 text-tf-body">
            <span
              aria-hidden="true"
              className={cn("h-2 w-2 flex-none translate-y-[-1px] rounded-sm bg-current", getSeriesTextClass(i))}
            />
            <span className="min-w-0 flex-1">
              {criterio.descripcion ?? "Criterio sin descripción"}
              {criterio.nota && <span className="text-muted-foreground"> · {criterio.nota}</span>}
            </span>
            <span className="tf-tnum font-semibold">
              {formatPercent(criterio.peso_pct, Number.isInteger(criterio.peso_pct) ? 0 : 1)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
