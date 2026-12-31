"use client";

/**
 * «De qué está hecho» el precio que se mira (CU-44): lo que cuesta, lo que se
 * gana y lo que se baja. Las líneas se leen; se editan aquí mismo cuando se pide.
 */

import * as React from "react";
import { Pencil } from "lucide-react";
import { Aviso, PanelEmpty, PanelError, PanelLoading, SUPERFICIE_PANEL } from "@/components/console/panel";
import { BarraComposicion, FilasComposicion, type PrecioMirado } from "@/components/pursuits/coste-composicion";
import { CosteEditor } from "@/components/pursuits/coste-editor";
import { Button } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { usePursuitCostes } from "@/hooks/use-pursuit-costes";
import { cn, formatCurrency, formatPercent } from "@/lib/utils";

export function CosteMargenPanel({
  pursuitId,
  licitacionId,
  precio,
}: {
  pursuitId: number;
  licitacionId: string;
  precio: PrecioMirado | null;
}) {
  const { data, isPending, error, refetch } = usePursuitCostes(pursuitId);
  const puedeEscribir = usePuedeEscribir();
  const [editando, setEditando] = React.useState(false);
  const id = React.useId();

  if (isPending) return <PanelLoading height={260} />;
  const lineas = data?.lineas ?? [];
  const margen = data?.resumen ? precio?.margen_eur : null;
  const enEditor = puedeEscribir && (editando || lineas.length === 0);

  return (
    <section aria-labelledby={id} className={cn(SUPERFICIE_PANEL, "min-w-0")}>
      <div className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2 md:px-5">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 id={id} className="font-display text-tf-title font-semibold">
            De qué está hecho
          </h2>
          <p className="text-tf-meta text-muted-foreground">Sin IVA. Solo lo ve tu organización.</p>
        </div>
        {margen != null ? (
          <p className="text-tf-body flex items-baseline gap-2">
            {margen < 0 ? "Pierdes" : "Margen"}
            <strong
              className={cn(
                "tf-tnum font-display text-tf-title font-semibold",
                margen < 0 ? "text-destructive" : "text-success",
              )}
            >
              {formatCurrency(Math.abs(margen))}
            </strong>
            {precio?.margen_pct != null ? <span>{formatPercent(precio.margen_pct * 100)}</span> : null}
          </p>
        ) : null}
      </div>
      {!data ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar el coste de la oferta"
          error={error}
          onRetry={() => void refetch()}
          className="px-4 md:px-5"
        />
      ) : (
        <>
          {data.resumen ? (
            <div className="px-4 pb-4 md:px-5">
              <BarraComposicion coste={data} precio={precio} />
            </div>
          ) : lineas.length > 0 ? (
            <Aviso tone="warning" role="note" title="Falta el coste directo" className="mx-4 mb-4 md:mx-5">
              Lo guardado son solo indirectos o líneas a cero. Con lo que cuesta ejecutar el contrato verás el margen de
              cada precio.
            </Aviso>
          ) : null}
          {data.resumen && precio && margen == null ? (
            <p className="text-tf-meta text-muted-foreground px-4 pb-3 md:px-5">
              El margen a {formatCurrency(precio.precio_eur)} se calcula al guardarlo como oferta prevista.
            </p>
          ) : null}
          {enEditor ? (
            <CosteEditor coste={data} pursuitId={pursuitId} licitacionId={licitacionId} onEditando={setEditando} />
          ) : lineas.length > 0 ? (
            <>
              <FilasComposicion coste={data} precio={data.resumen ? precio : null} />
              {puedeEscribir ? (
                <div className="border-divider-subtle border-t px-4 py-3 md:px-5">
                  <Button type="button" size="sm" variant="outline" onClick={() => setEditando(true)}>
                    <Pencil aria-hidden="true" />
                    Editar el coste
                  </Button>
                </div>
              ) : null}
            </>
          ) : (
            <PanelEmpty
              size="linea"
              title="Falta el coste de la oferta"
              hint="Tu rol es de solo lectura: cuando alguien del equipo lo añada, verás aquí el margen."
              className="px-4 md:px-5"
            />
          )}
        </>
      )}
    </section>
  );
}
