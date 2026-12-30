"use client";

/**
 * La tabla agregada de tecnologías (con su buscador local) y la lista de las
 * veinte licitaciones con más score.
 *
 * El buscador filtra en cliente sobre lo que ya vino: el endpoint devuelve el
 * agregado completo, así que no hay nada que volver a pedir.
 */

import { useState } from "react";

import { CotaScore } from "@/components/console/chip-banda";
import { Panel, PanelLoading, PanelTitle } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Input } from "@/components/ui/input";
import { Pista } from "@/components/ui/pista";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatCurrency, formatNumber, formatPercent } from "@/lib/utils";
import { Search } from "lucide-react";

import type { ScoredItem, TecnologiaItem } from "../_hooks/use-tecnologias-view";

export function TecnologiasTabla({
  filas,
  filter,
  onFilterChange,
  isLoading,
}: {
  filas: TecnologiaItem[];
  filter: string;
  onFilterChange: (value: string) => void;
  isLoading: boolean;
}) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title="Todas las tecnologías" />
      <div className="relative mb-3 max-w-sm">
        <Search
          className="text-muted-foreground absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2"
          aria-hidden="true"
        />
        <Input
          data-search-input
          placeholder="Buscar tecnología…"
          aria-label="Buscar tecnología"
          value={filter}
          onChange={(e) => onFilterChange(e.target.value)}
          className="pl-8"
        />
      </div>
      {isLoading ? (
        <div className="space-y-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </div>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Tecnología</TableHead>
              <TableHead className="text-right">Licitaciones</TableHead>
              <TableHead className="text-right">Importe</TableHead>
              <TableHead className="text-right">Adjudicadas</TableHead>
              <TableHead className="text-right">% del total</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filas.map((item, idx) => (
              <TableRow key={idx}>
                <TableCell className="font-medium">{item.tecnologia}</TableCell>
                <TableCell numeric>{formatNumber(item.count)}</TableCell>
                <TableCell numeric>{formatCurrency(item.importe)}</TableCell>
                <TableCell numeric>{formatPercent(item.pct_adjudicado)}</TableCell>
                <TableCell numeric>{formatPercent(item.pct)}</TableCell>
              </TableRow>
            ))}
            {filas.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground py-8 text-center">
                  {filter
                    ? "Ninguna tecnología coincide con la búsqueda."
                    : "Ninguna licitación del ámbito actual tiene tecnología identificada."}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}

/** Las que caben junto al gráfico de barras; el resto, a un clic. */
const PUNTUADAS_A_LA_VISTA = 5;

/**
 * La banda la decide el backend (ADR-014): la cota pinta `band`, no un umbral
 * del score calculado aquí. El título abre la ficha como en el resto de listas.
 */
export function TecnologiasTopScore({ items, isLoading = false }: { items: ScoredItem[]; isLoading?: boolean }) {
  const [todas, setTodas] = useState(false);
  return (
    <Panel className="min-w-0">
      <PanelTitle
        title="Mejor puntuadas"
        actions={
          items.length > PUNTUADAS_A_LA_VISTA && (
            <Button variant="outline" size="sm" aria-expanded={todas} onClick={() => setTodas((t) => !t)}>
              {todas ? `Ver solo ${PUNTUADAS_A_LA_VISTA}` : `Ver las ${formatNumber(items.length)}`}
            </Button>
          )
        }
      />
      {isLoading && <PanelLoading height={420} />}
      <ul className="divide-divider divide-y">
        {items.slice(0, todas ? undefined : PUNTUADAS_A_LA_VISTA).map((item) => (
          <li key={item.id_externo} className="flex items-start gap-3 py-3 first:pt-1 last:pb-0">
            <span>
              <span className="sr-only">Puntuación, banda {item.band}: </span>
              <CotaScore score={item.score} banda={item.band} size="md" />
            </span>
            <div className="min-w-0 flex-1">
              <Pista contenido={item.titulo ?? item.id_externo}>
                <EnlaceFicha
                  idExterno={item.id_externo}
                  className="text-tf-body hover:text-primary line-clamp-2 font-medium"
                >
                  <TituloLicitacion titulo={item.titulo || item.id_externo} />
                </EnlaceFicha>
              </Pista>
              <div className="text-tf-meta text-muted-foreground mt-0.5 flex flex-wrap items-baseline gap-x-3">
                <span className="tf-tnum text-foreground font-medium">{formatCurrency(item.importe)}</span>
                {item.organo_contratacion && <span className="min-w-0 truncate">{item.organo_contratacion}</span>}
                <span className="text-tf-micro font-mono">{item.id_externo}</span>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
