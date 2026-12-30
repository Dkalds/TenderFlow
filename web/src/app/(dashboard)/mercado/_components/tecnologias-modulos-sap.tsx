"use client";

/**
 * Los módulos SAP que mencionan las licitaciones del ámbito, con su importe
 * medio: la referencia de precio de quien vende SAP. Vienen contados del
 * backend; aquí solo se ordenan.
 */

import { Panel, PanelTitle } from "@/components/console/panel";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Skeleton } from "@/components/ui/skeleton";
import { CABECERA_COLUMNA, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useSortToggle } from "@/hooks/use-sort-toggle";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";

type ModuloSap = Schemas["ModuloSapEntry"];
type ClaveOrden = keyof ModuloSap;

// El importe medio, antes que el total: es la cifra del título, y en un teléfono
// la última columna queda fuera hasta que se desplaza la tabla.
const COLUMNAS: [ClaveOrden, string][] = [
  ["modulo", "Módulo"],
  ["count", "Licitaciones"],
  ["importe_medio", "Importe medio"],
  ["importe", "Importe total"],
];

/** El nombre entra A→Z; las cifras, de mayor a menor. */
const SENTIDO_INICIAL = (clave: ClaveOrden): "asc" | "desc" => (clave === "modulo" ? "asc" : "desc");

function ordenar(filas: ModuloSap[], clave: ClaveOrden, sentido: "asc" | "desc"): ModuloSap[] {
  const signo = sentido === "asc" ? 1 : -1;
  return [...filas].sort((a, b) => {
    const va = a[clave];
    const vb = b[clave];
    // Sin importe medio, al final en los dos sentidos.
    if (va == null || vb == null) return Number(va == null) - Number(vb == null);
    return signo * (typeof va === "string" ? va.localeCompare(String(vb)) : va - Number(vb));
  });
}

export function TecnologiasModulosSap({ filas, isLoading }: { filas: ModuloSap[]; isLoading: boolean }) {
  const { sortKey, sortDir, toggleSort } = useSortToggle<ClaveOrden>("count", "desc", SENTIDO_INICIAL);

  return (
    <Panel id="modulos-sap" className="min-w-0 scroll-mt-4">
      <PanelTitle title="Importe medio por módulo SAP" />
      {isLoading ? (
        <div className="space-y-2">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </div>
      ) : (
        <Table aria-label="Módulos SAP">
          <TableHeader>
            <TableRow>
              {COLUMNAS.map(([clave, label]) => {
                const activa = sortKey === clave;
                return (
                  <TableHead
                    key={clave}
                    aria-sort={activa ? (sortDir === "asc" ? "ascending" : "descending") : "none"}
                    className={cn(clave !== "modulo" && "text-right")}
                  >
                    {/* La versal va en el botón: el navegador no se la hereda. */}
                    <button
                      type="button"
                      onClick={() => toggleSort(clave)}
                      className={cn(
                        CABECERA_COLUMNA,
                        "group hover:text-foreground inline-flex items-center gap-1 transition-colors",
                        activa && "text-foreground",
                      )}
                    >
                      {label}
                      <IndicadorOrden direccion={activa ? sortDir : null} />
                    </button>
                  </TableHead>
                );
              })}
            </TableRow>
          </TableHeader>
          <TableBody>
            {ordenar(filas, sortKey, sortDir).map((fila) => (
              <TableRow key={fila.modulo}>
                <TableCell className="font-medium">{fila.modulo}</TableCell>
                <TableCell numeric>{formatNumber(fila.count)}</TableCell>
                <TableCell numeric>{formatCurrency(fila.importe_medio)}</TableCell>
                <TableCell numeric>{formatCurrency(fila.importe)}</TableCell>
              </TableRow>
            ))}
            {filas.length === 0 && (
              <TableRow>
                <TableCell colSpan={COLUMNAS.length} className="text-muted-foreground py-8 text-center">
                  Ninguna licitación SAP del ámbito actual menciona un módulo.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}
