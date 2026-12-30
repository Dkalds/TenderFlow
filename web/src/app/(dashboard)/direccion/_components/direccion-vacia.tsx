"use client";

/**
 * Dirección sin ninguna oportunidad, ni abierta ni cerrada: un solo vacío con
 * lo que se verá aquí y el primer paso para llenarlo.
 *
 * Debajo queda lo que sirve sin oportunidades: fijar el objetivo del año, lo que
 * la empresa ya ganó según lo publicado a su NIF (o cómo declararlo) y los
 * ajustes que salen de los descartes del Radar.
 */
import Link from "next/link";
import { RadioTower } from "lucide-react";

import { Panel, PanelEmpty, PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { buttonVariants } from "@/components/ui/button";
import type { Schemas } from "@/lib/api-types";
import { AjustesSugeridos } from "./ajustes-sugeridos";
import { HistorialPublico } from "./historial-publico";
import { ObjetivoDireccion } from "./objetivo-direccion";

/** Los bloques de Resultado, con el título que llevan cuando hay datos. */
const BLOQUES = [
  { titulo: "Cifras del periodo", descripcion: "Importe ganado, tasa de éxito, pipeline y duración del ciclo." },
  { titulo: "Dónde ganamos", descripcion: "Tasa de éxito por tecnología, importe, procedimiento y órgano." },
  { titulo: "Por qué perdemos", descripcion: "Los motivos de cada pérdida y de cada retirada." },
  { titulo: "¿El Radar ordena bien?", descripcion: "Si lo que puntúa más alto se gana más." },
  { titulo: "¿Aciertan las probabilidades?", descripcion: "La de cada etapa, frente a lo que acabas ganando." },
  { titulo: "Preventa y resultado", descripcion: "Horas y coste de preventa, margen y saldo." },
];

export function DireccionVacia({ cuadro }: { cuadro: Schemas["CuadroDireccion"] }) {
  return (
    <div className="flex flex-col gap-6">
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title="Todavía no hay resultados que medir"
          hint={`Abre tu primera oportunidad desde el Radar y registra cómo acaba. Con ${cuadro.n_minimo ?? 5} ganadas o perdidas verás la tasa de éxito.`}
          action={
            <Link href="/radar" className={buttonVariants()}>
              <RadioTower aria-hidden="true" />
              Ir al Radar
            </Link>
          }
          muestra={BLOQUES}
        />
      </div>
      {/* `auto-cols-fr`: si solo llega uno de los dos, ocupa la fila entera. */}
      <div className="grid gap-4 lg:auto-cols-fr lg:grid-flow-col">
        {cuadro.objetivo ? (
          <ObjetivoDireccion objetivo={cuadro.objetivo} organizationId={cuadro.organization_id} sinOportunidades />
        ) : null}
        {cuadro.historial_publico ? (
          <HistorialPublico historial={cuadro.historial_publico} organizationId={cuadro.organization_id} />
        ) : null}
      </div>
      {cuadro.recomendaciones?.length ? (
        <Panel className="text-tf-meta">
          <PanelTitle as="h2" title="Ajustes para revisar con el equipo" />
          <AjustesSugeridos recomendaciones={cuadro.recomendaciones} />
        </Panel>
      ) : null}
    </div>
  );
}
