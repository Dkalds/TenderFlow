"use client";

import * as React from "react";
import { PanelEmpty } from "@/components/console/panel";
import { CotaScore } from "@/components/console/chip-banda";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ComparacionFichasTabla } from "@/components/pliego/comparar-fichas";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { MAX_COMPARAR } from "@/hooks/use-comparar-fichas";
import { Th } from "@/components/ui/table";
import { cn, EMPTY, formatCurrency, formatDate } from "@/lib/utils";
import { estadoLabel } from "@/lib/estados";
import { fuenteOrigen } from "@/lib/fuentes";
import { resolverCodigo } from "@/lib/procedimientos";
import { nombreTecnologia } from "@/lib/tecnologias";
import type { MetaFilters } from "@/hooks/use-meta-filters";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

interface ComparatorProps {
  items: LicitacionDetail[];
  onClose: () => void;
  /**
   * Catálogo CODICE de `/meta/filters`, para rotular el tipo de contrato
   * («Servicios» y no «2»). Opcional: sin él sale el código, que es el dato.
   */
  catalogo?: Pick<MetaFilters, "tipo_contrato">;
  /** Una línea sobre la tabla: qué falta todavía o qué no se pudo cargar. */
  aviso?: React.ReactNode;
}

const COMPARE_FIELDS: { key: keyof LicitacionDetail; label: string }[] = [
  { key: "organo_contratacion", label: "Órgano de contratación" },
  { key: "importe", label: "Importe" },
  { key: "estado", label: "Estado" },
  { key: "fuente", label: "Fuente" },
  { key: "ccaa", label: "CCAA" },
  { key: "provincia", label: "Provincia" },
  { key: "cpv", label: "CPV" },
  { key: "tecnologia", label: "Tecnología" },
  { key: "tipo_contrato", label: "Tipo de contrato" },
  { key: "fecha_publicacion", label: "Fecha publicación" },
  { key: "fecha_limite", label: "Fecha límite" },
  { key: "fecha_inicio", label: "Inicio de ejecución" },
  { key: "fecha_fin", label: "Fin de ejecución" },
  { key: "descripcion", label: "Descripción" },
];

function formatValue(key: string, value: unknown, catalogo: ComparatorProps["catalogo"]): string {
  if (value == null || value === "") return EMPTY;
  if (key === "importe") return formatCurrency(value as number);
  if (key.startsWith("fecha")) return formatDate(value as string);
  if (key === "estado") return estadoLabel(String(value));
  if (key === "tecnologia") return nombreTecnologia(String(value));
  if (key === "fuente") return fuenteOrigen(String(value))?.corta ?? String(value);
  if (key === "tipo_contrato")
    return resolverCodigo(catalogo, "tipo_contrato", String(value))?.etiqueta ?? String(value);
  return String(value);
}

export function Comparator({ items, onClose, catalogo, aviso }: ComparatorProps) {
  // F2.8 — las fichas del pliego se comparan a petición: la tabla de arriba
  // es lo que ya se ve en el listado, y la de fichas es la que decide entre
  // dos pliegos (solvencia, criterios, garantías). Montada sólo al pedirla.
  const [conFichas, setConFichas] = React.useState(false);
  const puedeFichas = items.length >= 2 && items.length <= MAX_COMPARAR;
  return (
    // Centered modal, so DialogContent keeps the default transform-origin:
    // center rather than the trigger-anchored origin used by Sheet/DropdownMenu/
    // Popover (apple-design §7 / emil-design-eng: modals are exempt).
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] w-[calc(100%-2rem)] max-w-6xl overflow-y-auto">
        <DialogTitle>Comparar licitaciones</DialogTitle>
        {items.length > 1 && <DialogDescription className="mt-1">En gris, lo que coincide en todas.</DialogDescription>}
        <div className="mt-4 overflow-x-auto">
          {aviso}
          {items.length === 0 ? (
            <PanelEmpty size="sm" hint="No hay licitaciones para comparar." />
          ) : (
            <table className="text-tf-body w-full lg:table-fixed">
              <caption className="sr-only">Comparación de licitaciones</caption>
              <thead>
                <tr className="border-border border-b align-bottom">
                  <Th className="w-40 py-2 pr-4 text-left">Campo</Th>
                  {items.map((item) => (
                    <th key={item.id_externo} scope="col" className="min-w-44 px-3 py-2 text-left font-normal">
                      {item.score != null && <CotaScore score={item.score} banda={item.band} className="mb-2" />}
                      <span className="line-clamp-3 font-semibold text-pretty">
                        <TituloLicitacion titulo={item.titulo ?? item.id_externo} />
                      </span>
                      <span className="text-tf-micro text-muted-foreground mt-1 block font-mono">
                        {item.expediente ?? item.id_externo}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {COMPARE_FIELDS.map(({ key, label }) => {
                  const values = items.map((item) => formatValue(key, item[key], catalogo));
                  const allSame = values.every((v) => v === values[0]);

                  return (
                    <tr key={key} className="border-border border-b last:border-b-0">
                      <th scope="row" className="text-muted-foreground py-2 pr-4 text-left font-medium">
                        {label}
                      </th>
                      {values.map((val, i) => (
                        <td
                          key={i}
                          // Casi todo difiere entre expedientes: lo que se aparta
                          // es lo que coincide, en gris.
                          className={cn(
                            "px-3 py-2",
                            allSame && items.length > 1 && "text-muted-foreground",
                            key === "importe" && "tf-tnum font-semibold",
                            key === "cpv" && "font-mono",
                            // La descripción entera haría la tabla ilegible: cuatro
                            // líneas bastan para ver si dos objetos se parecen.
                            key === "descripcion" && "text-tf-meta align-top",
                          )}
                        >
                          {key === "estado" ? (
                            <Badge size="sm" variant="outline">
                              {val}
                            </Badge>
                          ) : key === "descripcion" ? (
                            <span className="line-clamp-4">{val}</span>
                          ) : (
                            val
                          )}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          {puedeFichas && (
            <section className="border-border mt-6 border-t pt-4" aria-label="Fichas del pliego">
              {conFichas ? (
                // Cabeceras por expediente, como la tabla de arriba: las dos se
                // leen columna contra columna.
                <ComparacionFichasTabla
                  ids={items.map((item) => item.id_externo)}
                  etiquetas={Object.fromEntries(items.map((item) => [item.id_externo, item.expediente]))}
                />
              ) : (
                <Button variant="outline" size="sm" onClick={() => setConFichas(true)}>
                  Comparar también las fichas del pliego
                </Button>
              )}
            </section>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
