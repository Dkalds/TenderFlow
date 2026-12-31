"use client";

/** Lo que conviene afinar del perfil, cada cosa con su arreglo de un clic. */

import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { textoDeHallazgo, type Hallazgo } from "../../_lib/textos";

export function Chequeo({
  hallazgos,
  paraTi,
  avisadas,
  onArreglar,
}: {
  hallazgos: readonly Hallazgo[];
  paraTi: number;
  /** Las palabras de las que ya se ha pedido el aviso. */
  avisadas: readonly string[];
  onArreglar: (hallazgo: Hallazgo) => void;
}) {
  const n = hallazgos.length;
  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Chequeo"
        className={n === 0 ? "mb-0" : undefined}
        hint={n === 0 ? "Todo en orden." : n === 1 ? "1 cosa por afinar" : `${n} cosas por afinar`}
      />
      {n > 0 && (
        <ul className="divide-divider grid gap-x-8 max-lg:divide-y lg:auto-cols-fr lg:grid-flow-col">
          {hallazgos.map((hallazgo) => {
            const { titulo, detalle, accion } = textoDeHallazgo(hallazgo, paraTi);
            return (
              <li key={`${hallazgo.codigo}-${hallazgo.termino}`} className="flex items-start gap-3 max-lg:py-3">
                <div className="min-w-0 flex-1">
                  <p className="text-tf-body font-semibold">{titulo}</p>
                  <p className="text-tf-meta text-muted-foreground mt-0.5 text-pretty">{detalle}</p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  className="flex-none"
                  aria-label={`${accion}: ${titulo}`}
                  disabled={hallazgo.codigo === "palabra_sin_abiertas" && avisadas.includes(hallazgo.termino)}
                  onClick={() => onArreglar(hallazgo)}
                >
                  {accion}
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
