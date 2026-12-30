"use client";

/**
 * El formulario de familias y fabricantes de una tarjeta de la cola (spec
 * §3.3: «el formulario pide `es_ti`, familias y fabricantes»).
 *
 * Ofrece la taxonomía entera, que sirve la API (`GET /feedback/taxonomia`),
 * agrupada por nivel. No depende del modelo: hasta ahora la única forma de
 * elegir familia eran los chips de puntuación del `TechnologyClassifier`, que
 * no está publicado en producción, así que «Es TI: elige familia» no se podía
 * pulsar nunca. Los chips siguen como información cuando hay modelo.
 *
 * La selección es una lista ordenada: la primera etiqueta es la principal.
 */

import { ROTULO_DATO } from "@/components/console/panel";
import { cn } from "@/lib/utils";
import type { EtiquetaTaxonomia } from "../../_lib/active-learning";

const GRUPOS = [
  { tipo: "categoria", titulo: "Familias" },
  { tipo: "fabricante", titulo: "Fabricantes" },
] as const;

export function SelectorTaxonomia({
  taxonomia,
  seleccion,
  onToggle,
}: {
  taxonomia: EtiquetaTaxonomia[];
  seleccion: string[];
  onToggle: (codigo: string) => void;
}) {
  if (taxonomia.length === 0) return null;
  const principal = seleccion[0];

  return (
    <div className="space-y-3">
      <p className="text-tf-meta text-muted-foreground">
        Marca familias y fabricantes: la primera que marques es la principal.
      </p>
      {GRUPOS.map(({ tipo, titulo }) => (
        <div key={tipo} role="group" aria-label={titulo} className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[5.5rem_1fr]">
          <span aria-hidden="true" className={cn("sm:pt-1", ROTULO_DATO)}>
            {titulo}
          </span>
          <div className="flex flex-wrap gap-1.5">
            {taxonomia
              .filter((etiqueta) => etiqueta.tipo === tipo)
              .map((etiqueta) => {
                const marcada = seleccion.includes(etiqueta.codigo);
                return (
                  <button
                    key={etiqueta.codigo}
                    type="button"
                    aria-pressed={marcada}
                    onClick={() => onToggle(etiqueta.codigo)}
                    className={cn(
                      "text-tf-meta min-h-7 rounded-md border px-2 transition-colors duration-140 ease-out max-md:min-h-8",
                      marcada
                        ? "border-primary-line bg-primary-selected text-primary font-medium"
                        : "border-border hover:bg-primary-hover",
                    )}
                  >
                    {etiqueta.codigo === principal ? `${etiqueta.etiqueta} (principal)` : etiqueta.etiqueta}
                  </button>
                );
              })}
          </div>
        </div>
      ))}
    </div>
  );
}
