"use client";

/**
 * Detalle por tecnología: el selector y, con una elegida, sus tres KPIs y la
 * tabla de sus licitaciones. Sin elegir ninguna no se pide nada y el panel se
 * queda en una línea.
 */

import { Panel, PanelError, PanelTitle, StatCell, StatStrip } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EMPTY, formatCurrency, formatDate, formatNumber } from "@/lib/utils";
import { valorOEmpty } from "@/lib/cobertura";
import { estadoLabel } from "@/lib/estados";

import type { DetalleResponse, TecnologiaItem } from "../_hooks/use-tecnologias-view";

export function TecnologiasDetalle({
  items,
  selectedTech,
  onSelectTech,
  detalle,
  isLoading,
  error,
  onRetry,
}: {
  items: TecnologiaItem[];
  selectedTech: string;
  onSelectTech: (tecnologia: string) => void;
  detalle: DetalleResponse | undefined;
  isLoading: boolean;
  /** El fallo de la consulta del detalle: se dice, no se pinta una tabla vacía. */
  error?: unknown;
  onRetry?: () => void;
}) {
  return (
    <Panel className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <PanelTitle title="Detalle por tecnología" className="mb-0.5" />
          <p className="text-tf-meta text-muted-foreground">Sus cifras y sus licitaciones, una a una.</p>
        </div>
        <div className="flex items-center gap-2">
          {selectedTech && (
            <Button variant="ghost" size="sm" onClick={() => onSelectTech("")}>
              Limpiar
            </Button>
          )}
          <Select value={selectedTech || "__all__"} onValueChange={(v) => onSelectTech(v === "__all__" ? "" : v)}>
            <SelectTrigger className="w-56" aria-label="Tecnología">
              <SelectValue placeholder="Elige una tecnología" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__all__">Elige una tecnología</SelectItem>
              {items.map((t) => (
                <SelectItem key={t.tecnologia} value={t.tecnologia}>
                  {t.tecnologia}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {selectedTech && (
        <div className="mt-4">
          <DetalleElegida
            tecnologia={selectedTech}
            detalle={detalle}
            isLoading={isLoading}
            error={error}
            onRetry={onRetry}
          />
        </div>
      )}
    </Panel>
  );
}

function DetalleElegida({
  tecnologia,
  detalle,
  isLoading,
  error,
  onRetry,
}: {
  tecnologia: string;
  detalle: DetalleResponse | undefined;
  isLoading: boolean;
  error?: unknown;
  onRetry?: () => void;
}) {
  if (isLoading) {
    return (
      <div className="space-y-2">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-9 w-full" />
        ))}
      </div>
    );
  }
  if (error) {
    return <PanelError title={`No se pudo cargar el detalle de ${tecnologia}`} error={error} onRetry={onRetry} />;
  }
  const filas = detalle?.items ?? [];
  return (
    <div className="space-y-4">
      <StatStrip columns={3} sinMarco>
        <StatCell label="Licitaciones" value={formatNumber(detalle?.n ?? 0)} />
        <StatCell label="Importe total" value={valorOEmpty(detalle?.importe_total, formatCurrency)} />
        <StatCell label="Importe medio" value={valorOEmpty(detalle?.importe_medio, formatCurrency)} />
      </StatStrip>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Título</TableHead>
            <TableHead>Órgano</TableHead>
            <TableHead className="text-right">Importe</TableHead>
            <TableHead>Estado</TableHead>
            <TableHead>CCAA</TableHead>
            <TableHead>Publicación</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {filas.map((it) => (
            <TableRow key={it.id_externo}>
              <TableCell className="max-w-sm font-medium">
                <Pista contenido={it.titulo}>
                  <EnlaceFicha idExterno={it.id_externo} className="hover:text-primary line-clamp-2">
                    {it.titulo || it.id_externo}
                  </EnlaceFicha>
                </Pista>
              </TableCell>
              <TableCell className="max-w-[12rem]">
                <Pista contenido={it.organo_contratacion}>
                  <span className="block truncate">{it.organo_contratacion ?? EMPTY}</span>
                </Pista>
              </TableCell>
              <TableCell numeric>{it.importe != null ? formatCurrency(it.importe) : EMPTY}</TableCell>
              <TableCell>{it.estado ? estadoLabel(it.estado) : EMPTY}</TableCell>
              <TableCell>{it.ccaa ?? EMPTY}</TableCell>
              <TableCell className="whitespace-nowrap">
                {it.fecha_publicacion ? formatDate(it.fecha_publicacion) : EMPTY}
              </TableCell>
            </TableRow>
          ))}
          {filas.length === 0 && (
            <TableRow>
              <TableCell colSpan={6} className="text-muted-foreground py-8 text-center">
                {tecnologia} no tiene licitaciones en el ámbito actual.
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
