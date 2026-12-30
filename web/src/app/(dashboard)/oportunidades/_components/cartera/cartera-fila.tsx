"use client";

/**
 * Una fila de la tabla de Cartera.
 *
 * Todo lo accionable del contrato vive aquí y a **todos** los anchos: abrir la
 * oportunidad, ver la de renovación o prepararla, y sus obligaciones. Lo que la fila no cabe —el
 * resto del contrato y su cronología— es lo que enseña el inspector, y por eso
 * el botón que lo abre sólo existe a partir de `xl`: por debajo no habría
 * dónde pintarlo, y un control que no hace nada es peor que su ausencia.
 */
import Link from "next/link";
import { ClipboardCheck } from "lucide-react";
import { EnlaceIr } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { TableCell, TableRow } from "@/components/ui/table";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import type { ContratoCartera } from "@/lib/cartera";
import { plazoRestante, urgenciaCartera } from "@/lib/cartera";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, EMPTY, formatCompactCurrency } from "@/lib/utils";
import { PrepararRenovacion } from "../preparar-renovacion";
import { OrigenFin } from "./origen-fin";

export function CarteraFila({
  contrato,
  activo,
  onSeleccionar,
  onObligaciones,
}: {
  contrato: ContratoCartera;
  activo: boolean;
  onSeleccionar: () => void;
  onObligaciones: () => void;
}) {
  const urgencia = urgenciaCartera(contrato);
  const nombre = contrato.titulo ?? contrato.licitacion_id;

  return (
    <TableRow data-state={activo ? "selected" : undefined}>
      <TableCell className="max-w-[28rem]">
        <Link href={`/oportunidades/${contrato.pursuit_id}`} className="line-clamp-2 font-medium hover:underline">
          {nombre}
        </Link>
        <p className="text-tf-micro text-muted-foreground truncate">
          {contrato.organo_contratacion ?? "Órgano sin publicar"}
          {contrato.tecnologia ? ` · ${nombreTecnologia(contrato.tecnologia)}` : null}
        </p>
        {/* Sin borde: dos botones con caja por fila pesaban más que el contrato. */}
        <div className="mt-1 -ml-2.5 flex flex-wrap items-center gap-1">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="text-muted-foreground"
            aria-label={`Obligaciones de ${nombre}`}
            onClick={onObligaciones}
          >
            <ClipboardCheck aria-hidden="true" />
            Obligaciones
          </Button>
          {contrato.renovacion_pursuit_id ? (
            <EnlaceIr href={`/oportunidades/${contrato.renovacion_pursuit_id}`} className="text-tf-micro">
              Ver oportunidad de renovación
            </EnlaceIr>
          ) : (
            <PrepararRenovacion
              carteraId={contrato.id}
              licitacionVigente={contrato.licitacion_id}
              titulo={nombre}
              discreto
            />
          )}
        </div>
      </TableCell>
      <TableCell>
        {/* Sin fecha, la línea de abajo ya lo dice. */}
        {contrato.fecha_fin_efectiva && (
          <span className="tf-tnum whitespace-nowrap">{fechaCorta(contrato.fecha_fin_efectiva)}</span>
        )}
        <OrigenFin origen={contrato.fecha_fin_origen} />
        <p
          className={cn(
            "text-tf-micro",
            urgencia === "vencido" || urgencia === "pronto" ? "text-warning font-medium" : "text-muted-foreground",
          )}
        >
          {plazoRestante(contrato)}
        </p>
      </TableCell>
      <TableCell className="tf-tnum text-right">{contrato.prorrogas_aplicadas}</TableCell>
      <TableCell>
        {contrato.relicitacion_desde && contrato.relicitacion_hasta ? (
          <>
            <span className="tf-tnum whitespace-nowrap">
              {fechaCorta(contrato.relicitacion_desde)} – {fechaCorta(contrato.relicitacion_hasta)}
            </span>
            <p className="text-tf-micro text-muted-foreground">Estimación: 6 a 3 meses antes del fin</p>
          </>
        ) : (
          EMPTY
        )}
      </TableCell>
      <TableCell className="tf-tnum text-right">
        {contrato.importe_adjudicado != null ? formatCompactCurrency(contrato.importe_adjudicado) : EMPTY}
      </TableCell>
      <TableCell className="hidden text-right xl:table-cell">
        {/* Botón propio y no la fila entera como control: la fila ya lleva dos
            enlaces y el diálogo de renovación dentro, y anidarlos en un
            `role="button"` es el `nested-interactive` que el Radar ya se comió
            (C7.1). */}
        <Button
          type="button"
          size="xs"
          variant={activo ? "tinted" : "quiet"}
          aria-label={`Ver detalle de ${nombre}`}
          aria-expanded={activo}
          onClick={onSeleccionar}
        >
          Detalle
        </Button>
      </TableCell>
    </TableRow>
  );
}
