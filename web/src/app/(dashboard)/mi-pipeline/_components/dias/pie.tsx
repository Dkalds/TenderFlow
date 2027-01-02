"use client";

/** Al pie de la agenda por días: lo que queda fuera de ella y el paso a la lista. */

import { List } from "lucide-react";
import { EnlaceIr } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { formatNumber } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";

export function Pie({ agenda }: { agenda: Agenda }) {
  const { contratosLejanos, conteos } = agenda;
  return (
    <div data-slot="agenda-pie" className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {contratosLejanos > 0 && (
        <span className="text-tf-meta text-muted-foreground">
          {contratosLejanos === 1
            ? "1 contrato tuyo aún no pide nada."
            : `${formatNumber(contratosLejanos)} contratos tuyos aún no piden nada.`}
        </span>
      )}
      <EnlaceIr href="/oportunidades?vista=cartera">Todos tus contratos</EnlaceIr>
      {agenda.editable && agenda.sinReglas && <EnlaceIr href="/mi-watchlist">Crea tu primera regla</EnlaceIr>}
      <div className="flex flex-wrap gap-2 md:ml-auto">
        {conteos.triaje > 0 && (
          <Button type="button" variant="outline" size="sm" onClick={() => agenda.setCarril("triaje")}>
            Por triar <span className="tf-tnum font-semibold">{formatNumber(conteos.triaje)}</span>
          </Button>
        )}
        <Button type="button" variant="outline" size="sm" onClick={() => agenda.verLista(true)}>
          <List aria-hidden="true" />
          Ver en lista
        </Button>
      </div>
    </div>
  );
}
