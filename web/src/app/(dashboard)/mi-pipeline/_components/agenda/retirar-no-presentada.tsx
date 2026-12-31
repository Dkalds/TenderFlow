"use client";

/**
 * Confirmar que una oportunidad que ya no admite oferta **no se presentó** —o
 * que no se presentaron varias, de una vez.
 *
 * Es el gesto de la agenda sin deshacer: `withdrawn` es un estado terminal y la
 * API no reabre, así que aquí sí hay diálogo — a diferencia de completar una
 * tarea o descartar una señal, que se deshacen desde el aviso.
 *
 * Pregunta la causa, como las demás vías de retirar: «No nos presentamos» dice
 * qué pasó, no por qué, y sin ella no se sabe si falló el Radar o el equipo.
 * Varias a la vez comparten una sola causa.
 *
 * **Varias a la vez**, porque se acumulan: cinco plazos pasados eran cinco
 * diálogos idénticos. Con más de una se listan con su casilla, todas marcadas:
 * la que sí se presentó se desmarca y se queda donde estaba, para registrarla
 * en su ficha. Una confirmación sobre una lista que se puede leer y recortar es
 * una confirmación de verdad; cinco «Retirar» seguidos acaban siendo un tic.
 */

import * as React from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { CamposRetirada } from "@/components/pursuits/campos-retirada";
import type { CausaRetirada, Retirada } from "@/components/pursuits/selector-causa";
import { formatDate, formatNumber } from "@/lib/utils";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { claveDe } from "./agenda-meta";
import { cierreDelExpediente, tituloDe } from "./agenda-texto";

interface Props {
  /** Las oportunidades que esperan confirmación; vacío = diálogo cerrado. */
  items: readonly PipelineAgendaItem[];
  retirando: boolean;
  onCancelar: () => void;
  onConfirmar: (seleccion: readonly PipelineAgendaItem[], retirada: Retirada) => void;
  /** A dónde va el foco al confirmar: la fila que abrió el diálogo ya no está. */
  sinOrigen?: () => HTMLElement | null | undefined;
}

/** Por qué ya no admite oferta: la licitación se resolvió, o el plazo pasó. */
function porQue(item: PipelineAgendaItem): string {
  const cierre = cierreDelExpediente(item);
  if (cierre) return cierre;
  return item.due_date ? `Plazo: ${formatDate(item.due_date)}` : "Sin fecha límite";
}

function Fila({ item, marcada, onAlternar }: { item: PipelineAgendaItem; marcada: boolean; onAlternar: () => void }) {
  const tituloId = React.useId();
  return (
    <li className="flex items-start gap-2 py-1.5">
      <Checkbox
        checked={marcada}
        onCheckedChange={onAlternar}
        aria-labelledby={tituloId}
        className="mt-0.5 h-3.5 w-3.5"
      />
      <div className="min-w-0 flex-1">
        <span id={tituloId} className="text-tf-meta block">
          {tituloDe(item)}
        </span>
        <span className="text-tf-micro text-muted-foreground block">{porQue(item)}</span>
      </div>
    </li>
  );
}

function Confirmacion({ items, retirando, onCancelar, onConfirmar, sinOrigen }: Props) {
  const varias = items.length > 1;
  // Se guarda lo que se **deja fuera**: el punto de partida es retirarlas todas.
  const [fuera, setFuera] = React.useState<ReadonlySet<string>>(new Set());
  const seleccion = items.filter((item) => !fuera.has(claveDe(item)));
  const [codigo, setCodigo] = React.useState<CausaRetirada | null>(null);
  const [nota, setNota] = React.useState("");

  const alternar = (item: PipelineAgendaItem) => {
    const clave = claveDe(item);
    setFuera((previo) => {
      const siguiente = new Set(previo);
      if (siguiente.has(clave)) siguiente.delete(clave);
      else siguiente.add(clave);
      return siguiente;
    });
  };

  const unica = items[0];

  return (
    <Dialog open onOpenChange={(abierto) => (abierto ? undefined : onCancelar())}>
      <DialogContent sinOrigen={sinOrigen} className="w-[460px] max-w-[calc(100vw-2rem)]">
        <DialogTitle>{varias ? "Retirar las oportunidades" : "Retirar la oportunidad"}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">
          {varias
            ? "Desmarca la que sí se presentó: se queda en la agenda, para registrarla en su ficha."
            : tituloDe(unica)}
        </DialogDescription>

        {varias && (
          <ul className="divide-divider-subtle mb-4 max-h-[40vh] divide-y overflow-y-auto">
            {items.map((item) => (
              <Fila
                key={claveDe(item)}
                item={item}
                marcada={!fuera.has(claveDe(item))}
                onAlternar={() => alternar(item)}
              />
            ))}
          </ul>
        )}

        <CamposRetirada
          className="mb-4"
          codigo={codigo}
          nota={nota}
          disabled={retirando}
          onCambiar={(cambio) => {
            if (cambio.codigo) setCodigo(cambio.codigo);
            if (cambio.nota !== undefined) setNota(cambio.nota);
          }}
        />

        <p className="text-tf-meta text-muted-foreground mb-4">
          {varias
            ? "Se cierran como retiradas por la misma causa y salen de la agenda. No se pueden reabrir."
            : `${
                cierreDelExpediente(unica)
                  ? "La licitación ya está resuelta"
                  : `El plazo de presentación pasó${unica.due_date ? ` el ${formatDate(unica.due_date)}` : ""}`
              }. La oportunidad se cierra como retirada y sale de la agenda. No se puede reabrir.`}
        </p>

        <div className="flex items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onCancelar}>
            Cancelar
          </Button>
          {/* «Retirar» y no «Cerrar»: la X del diálogo ya se anuncia así, y dos
              botones con el mismo nombre y sentidos opuestos es justo lo que
              oye quien navega con lector de pantalla. */}
          <Button
            size="sm"
            disabled={retirando || seleccion.length === 0 || !codigo}
            onClick={() => codigo && onConfirmar(seleccion, { codigo, nota })}
          >
            {retirando
              ? "Retirando…"
              : varias && seleccion.length > 0
                ? `Retirar ${formatNumber(seleccion.length)}`
                : "Retirar"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function RetirarNoPresentada(props: Props) {
  if (props.items.length === 0) return null;
  // `key` por lo que se pide retirar: cada apertura parte de todas marcadas,
  // sin un efecto que resincronice la selección.
  return <Confirmacion key={props.items.map(claveDe).join("|")} {...props} />;
}
