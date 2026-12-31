"use client";

/**
 * La tira de KPIs de Tecnologías y la tarjeta de cobertura del clasificador.
 *
 * La segunda no es decorado: `sin_clasificar` es la métrica que dice cuánto del
 * corpus queda fuera de todo lo que la vista pinta encima, y por eso lleva su
 * denominador al lado y un CTA a la cola de etiquetado. Solo sale cuando avisa:
 * por debajo del 70 % clasificado (en ámbar) o sin total con que medirla.
 */

import Link from "next/link";

import { Panel, ROTULO_DATO, StatCell, StatStrip } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { cn, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";
import { valorOEmpty } from "@/lib/cobertura";
import { useAdmin } from "@/hooks/use-admin";

import type { TecnologiasResponse } from "../_hooks/use-tecnologias-view";

export function TecnologiasKpis({ data, isLoading }: { data: TecnologiasResponse | undefined; isLoading: boolean }) {
  const lider = data?.tecnologias?.find((t) => t.tecnologia === data.tecnologia_lider);
  return (
    // De la líder, lo que el titular no dice: sus licitaciones y su peso ya van en él.
    <StatStrip columns={4}>
      <StatCell
        destacado
        className="col-span-2"
        label="Tecnologías detectadas"
        value={formatNumber(data?.n_tecnologias ?? 0)}
        hint={data?.sin_clasificar ? `${formatNumber(data.sin_clasificar)} licitaciones sin clasificar` : undefined}
        loading={isLoading}
      />
      <StatCell
        label="Importe"
        value={valorOEmpty(lider?.importe, formatCompactCurrency)}
        hint={lider && `En ${lider.tecnologia}`}
        loading={isLoading}
      />
      <StatCell
        // Tras la protagonista quedan dos celdas: sin esto la última ocuparía otra fila entera.
        className="max-md:!col-span-1"
        label="Adjudicadas"
        value={valorOEmpty(lider?.pct_adjudicado, formatPercent)}
        hint={lider && `De las de ${lider.tecnologia}`}
        loading={isLoading}
      />
    </StatStrip>
  );
}

export function TecnologiasCobertura({
  data,
  isLoading,
}: {
  data: TecnologiasResponse | undefined;
  isLoading: boolean;
}) {
  const total = data?.total ?? 0;
  const sin = data?.sin_clasificar ?? 0;
  // Sin total no hay porcentaje: «0,0 %» afirmaba que no se clasificó nada.
  const pctClasificado = total > 0 ? ((total - sin) / total) * 100 : null;
  const low = pctClasificado != null && pctClasificado < 70;
  // La cola de etiquetado es de Ops (solo administración): a los demás el
  // botón los llevaba a una pantalla que no pueden abrir.
  const isAdmin = useAdmin();

  // Con buena cobertura el panel solo repetía la pista de «Tecnologías
  // detectadas» («N licitaciones sin clasificar») a todo el ancho. Sale cuando
  // tiene algo que avisar: por debajo del 70 %, o sin total con que medirla.
  // Mientras carga tampoco: un panel que sale con «…» y luego se va empujaba
  // todo lo de debajo en cada carga.
  if (!data || (!low && pctClasificado != null)) return null;

  return (
    <Panel
      className={cn("flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between", low && "border-warning/50")}
    >
      <div>
        <p className={ROTULO_DATO}>Licitaciones con tecnología identificada</p>
        <p className={cn("text-tf-title mt-1 font-semibold", low && "text-warning")}>
          {isLoading ? "…" : valorOEmpty(pctClasificado, formatPercent)}
        </p>
        <p className="text-tf-meta text-muted-foreground mt-0.5">
          {formatNumber(sin)} sin clasificar de {formatNumber(total)} licitaciones
          {low && ". Por debajo del 70 %, las cifras de esta vista se quedan cortas."}
        </p>
      </div>
      {isAdmin && (
        <Button asChild size="sm" variant={low ? "default" : "outline"}>
          <Link href="/active-learning">Revisar sin clasificar</Link>
        </Button>
      )}
    </Panel>
  );
}
