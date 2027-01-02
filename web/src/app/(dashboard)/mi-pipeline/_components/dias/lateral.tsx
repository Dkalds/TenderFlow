"use client";

/**
 * Lo que no es de un día: las ofertas presentadas, que esperan resultado, y los
 * contratos por renovar, en marcha desde que toca preparar su nuevo concurso. En la
 * lista, uno que se prepara desde hace dos meses saldría como atrasado.
 */

import * as React from "react";
import Link from "next/link";
import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { Button } from "@/components/ui/button";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { separarFormula } from "@/lib/formula-titulo";
import type { Agenda } from "../../_hooks/use-agenda";
import { claveDe, destinoDe } from "../agenda/agenda-meta";
import { cierreDelExpediente, importeDe } from "../agenda/agenda-texto";
import { AccionDeFila } from "./fila";
import { contextoDeContrato } from "./texto";

const TOPE = 3;

function Grupo({
  titulo,
  items,
  agenda,
  detalle,
}: {
  titulo: string;
  items: readonly PipelineAgendaItem[];
  agenda: Agenda;
  detalle: (item: PipelineAgendaItem) => string;
}) {
  const [todos, setTodos] = React.useState(false);
  const id = React.useId();
  if (items.length === 0) return null;
  const resto = items.length - TOPE;
  return (
    <section aria-labelledby={id} className="border-divider border-t px-4 py-4 first:border-t-0 @3xl:px-5">
      <h3 id={id} className="font-display text-tf-lede font-semibold">
        {titulo} <span className="tf-tnum text-muted-foreground">{formatNumber(items.length)}</span>
      </h3>
      <ul className="divide-divider-subtle divide-y">
        {items.slice(0, todos ? undefined : TOPE).map((item) => {
          const objeto = separarFormula(item.titulo ?? item.licitacion_id).resto;
          return (
            <li key={claveDe(item)} data-fila className="flex flex-col items-start gap-2 py-3 last:pb-0">
              <div className="min-w-0">
                <p className="text-tf-body font-medium text-pretty">
                  <Link href={destinoDe(item)} className="hover:text-primary rounded-sm hover:underline">
                    {item.organo ?? objeto}
                  </Link>
                </p>
                {item.organo && <p className="text-tf-meta text-muted-foreground line-clamp-2">{objeto}</p>}
                <p className="text-tf-meta text-muted-foreground">{detalle(item)}</p>
              </div>
              <AccionDeFila item={item} agenda={agenda} />
            </li>
          );
        })}
      </ul>
      {resto > 0 && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="mt-2"
          aria-expanded={todos}
          onClick={() => setTodos(!todos)}
        >
          {todos ? "Ver menos" : `Ver ${formatNumber(resto)} más`}
        </Button>
      )}
    </section>
  );
}

export function Lateral({
  presentadas,
  renovar,
  agenda,
  ahora,
  className,
}: {
  presentadas: readonly PipelineAgendaItem[];
  renovar: readonly PipelineAgendaItem[];
  agenda: Agenda;
  ahora: Date;
  className?: string;
}) {
  if (presentadas.length + renovar.length === 0) return null;
  return (
    <aside aria-label="Sin día fijado" className={cn(SUPERFICIE_PANEL, className)}>
      <Grupo
        titulo="Presentadas, a la espera"
        items={presentadas}
        agenda={agenda}
        detalle={(item) => {
          const importe = importeDe(item);
          return [
            cierreDelExpediente(item) ?? "Sin resultado todavía",
            importe != null && formatCompactCurrency(importe),
          ]
            .filter(Boolean)
            .join(" · ");
        }}
      />
      <Grupo
        titulo="Contratos por renovar"
        items={renovar}
        agenda={agenda}
        detalle={(item) => contextoDeContrato(item, ahora)}
      />
    </aside>
  );
}
