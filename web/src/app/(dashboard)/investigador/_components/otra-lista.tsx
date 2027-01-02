"use client";

/** Los contratos de una parte de la respuesta —un mes, una empresa, un año—, sin cambiar la pregunta. */

import { useState, type ReactNode } from "react";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { cn } from "@/lib/utils";
import { usePregunta } from "../_hooks/use-preguntas";
import { compactar, type Ficha } from "../_lib/ficha";
import { InvestigadorSkeleton } from "./investigador-feedback";
import { Dudosos, Herramientas, ListaContratos, MostrarMas, type Marcado } from "./lista-contratos";
import { Avisos } from "./respuesta-comun";
import { ATENUADO_SOLO } from "./sobre-banda";

export function OtraLista({
  ficha,
  titulo,
  detalle,
  accion,
  ...marcado
}: {
  ficha: Ficha;
  titulo: string;
  detalle?: ReactNode;
  /** Otra salida, junto al orden y el CSV. */
  accion?: ReactNode;
} & Marcado) {
  const [orden, setOrden] = useState(ficha.orden);
  const pedida = compactar({ ...ficha, orden });
  const { respuesta, contratos, error, refetch, isPlaceholderData, ...mas } = usePregunta({ ficha: pedida });

  if (!respuesta) {
    return error != null ? (
      <PanelError title="No se pudieron cargar los contratos" error={error} onRetry={() => void refetch()} />
    ) : (
      <InvestigadorSkeleton />
    );
  }
  const { total, total_dudosos: totalDudosos, dudosos = [] } = respuesta;
  const herramientas = (
    <>
      <Herramientas
        ficha={pedida}
        corregir={(nueva) => setOrden(nueva.orden)}
        ordenable={Math.max(total, dudosos.length) > 1}
        respondida={pedida}
        encontrados={total + totalDudosos}
      />
      {accion}
    </>
  );
  return (
    <div aria-busy={isPlaceholderData} className={cn(ATENUADO_SOLO, "space-y-5")}>
      {contratos.length > 0 && (
        <ListaContratos
          titulo={titulo}
          detalle={detalle}
          herramientas={herramientas}
          pie={
            mas.hasNextPage && (
              <MostrarMas
                onClick={() => void mas.fetchNextPage()}
                cargando={mas.isFetchingNextPage}
                fallo={mas.isFetchNextPageError}
              />
            )
          }
          contratos={contratos}
          grupo="cumple"
          {...marcado}
        />
      )}
      {dudosos.length > 0 && (
        <Dudosos
          dudosos={dudosos}
          total={totalDudosos}
          de={contratos.length === 0 ? titulo : undefined}
          herramientas={contratos.length === 0 && herramientas}
          {...marcado}
        />
      )}
      {contratos.length + dudosos.length === 0 && (
        <PanelEmpty title={`${titulo}: no hay contratos que enseñar`} action={accion} />
      )}
      <Avisos avisos={respuesta.avisos} salida="listado" />
    </div>
  );
}
