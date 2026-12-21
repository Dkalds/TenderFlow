"use client";

import * as React from "react";
import { BarraPct } from "@/components/console/dibujos";
import { PanelEmpty, claseContador } from "@/components/console/panel";
import { PursuitCard } from "@/components/pursuits/pursuit-card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import type { EtiquetaAplicada } from "@/hooks/use-etiquetas";
import { agruparPorExpediente, type Fase, type FaseKey, type ImporteFase } from "../_lib/fases";
import { MoverMenu } from "./mover-menu";

/**
 * Una columna del tablero: su cabecera y su zona de soltado.
 *
 * La cabecera dice cuántas hay y cuánto se licita en ellas, con una barra
 * sobre la fase de más importe: el tablero se lee como un embudo. El importe
 * llega sumado de `/pursuits/metrics` (`oportunidades_por_estado`) y nunca se
 * suma de las tarjetas: el listado viene paginado. Con filtros no se pinta,
 * porque esa cifra es la de toda la organización y no la de lo que se ve.
 *
 * `aceptaSoltar` lo decide el flujo (`_lib/flujo.ts`) para la tarjeta que se
 * arrastra. Una columna que no la acepta no llama a `preventDefault`, y el
 * navegador enseña el cursor de «aquí no» en vez de dejar soltar para que
 * luego el backend lo rechace. Una tarjeta cerrada no se arrastra ni lleva
 * menú: ya no tiene adónde ir.
 */
export function TableroColumna({
  fase,
  items,
  importe,
  etiquetasPorId,
  cargando,
  activa,
  aceptaSoltar,
  arrastrandoId,
  onSobrevolar,
  onSalir,
  onSoltarEnColumna,
  onArrastrar,
  onFinArrastre,
  onMover,
}: {
  fase: Fase;
  items: Pursuit[];
  /** Importe de licitación de la fase y su tamaño frente a la mayor, 0-100. */
  importe?: ImporteFase;
  etiquetasPorId: Record<string, readonly EtiquetaAplicada[]>;
  cargando: boolean;
  activa: boolean;
  aceptaSoltar: boolean;
  arrastrandoId: number | null;
  onSobrevolar: () => void;
  onSalir: () => void;
  onSoltarEnColumna: () => void;
  onArrastrar: (pursuit: Pursuit) => void;
  onFinArrastre: () => void;
  onMover: (pursuit: Pursuit, destino: FaseKey) => void;
}) {
  const tarjeta = (pursuit: Pursuit, enExpediente: boolean) => {
    const cerrada = esTerminal(pursuit.status);
    return (
      <PursuitCard
        key={pursuit.id}
        pursuit={pursuit}
        enExpediente={enExpediente}
        etiquetas={etiquetasPorId[String(pursuit.id)]}
        arrastrando={arrastrandoId === pursuit.id}
        onArrastrar={cerrada ? undefined : onArrastrar}
        onSoltar={onFinArrastre}
        acciones={
          cerrada ? undefined : (
            <MoverMenu pursuit={pursuit} onMover={(destino) => onMover(pursuit, destino)} />
          )
        }
      />
    );
  };

  const arrastrandoAjena = arrastrandoId != null && !aceptaSoltar;

  return (
    <section
      aria-label={fase.titulo}
      className={cn(
        "flex min-h-0 min-w-0 flex-col transition-[background-color,opacity] duration-150 ease-out",
        activa ? "bg-primary-hover" : "bg-background",
        arrastrandoAjena && "opacity-55",
      )}
    >
      <div className="flex-none px-3 pt-2.5">
        <div className="flex items-center gap-1.5">
          <h2 className="text-tf-meta font-semibold">{fase.titulo}</h2>
          <div className="flex-1" />
          <span className={cn(claseContador(items.length > 0), "py-0.5")}>{items.length}</span>
        </div>
        <p className="text-muted-foreground mt-1 text-tf-micro md:min-h-[28px]">
          {fase.descripcion}
        </p>
        {/* La fila existe aunque la fase no tenga cifra: si no, las tarjetas de
            esa columna empezarían más arriba que las de al lado. */}
        <div className={cn("mt-1.5 mb-2 md:min-h-[24px]", !importe && "max-md:hidden")}>
          {importe ? (
            <>
              <p className="tf-tnum mb-1 flex items-baseline gap-1 text-tf-micro">
                <span className="font-semibold">{formatCompactCurrency(importe.valor)}</span>
                <span className="text-muted-foreground truncate">
                  en licitación{importe.sinImporte > 0 && `, ${formatNumber(importe.sinImporte)} sin importe`}
                </span>
              </p>
              <BarraPct pct={importe.pct} className="h-1" />
            </>
          ) : null}
        </div>
      </div>

      {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions -- zona de soltado: arrastrar es un atajo de puntero sobre una acción que el teclado ya tiene entera en el menú «Mover a» de cada tarjeta, así que la zona no necesita rol ni foco propios */}
      <div
        onDragOver={(event) => {
          // Sin `preventDefault` el navegador no considera la zona soltable y
          // el `drop` no llega nunca: es justo lo que se quiere donde el flujo
          // no deja llevar la tarjeta.
          if (!aceptaSoltar) return;
          event.preventDefault();
          onSobrevolar();
        }}
        onDragLeave={(event) => {
          // `dragleave` también salta al pasar de la zona a una tarjeta suya:
          // eso no es salir, y apagar la columna para volver a encenderla en el
          // siguiente `dragover` hacía parpadear el resalte y re-renderizaba el
          // tablero entero en cada cruce.
          const destino = event.relatedTarget;
          if (destino instanceof Node && event.currentTarget.contains(destino)) return;
          onSalir();
        }}
        onDrop={(event) => {
          event.preventDefault();
          if (aceptaSoltar) onSoltarEnColumna();
        }}
        className={cn(
          "relative flex min-h-0 flex-1 flex-col gap-2 border-t px-2.5 py-2.5 md:overflow-y-auto",
          activa ? "border-primary-line-strong" : "border-divider-subtle",
        )}
      >
        {cargando ? (
          <>
            <Skeleton className="h-32 rounded-xl" />
            <Skeleton className="h-32 rounded-xl" />
          </>
        ) : items.length ? (
          agruparPorExpediente(items).map((grupo) =>
            grupo.items.length === 1 ? (
              tarjeta(grupo.items[0], false)
            ) : (
              <section
                key={grupo.licitacionId}
                aria-label={grupo.titulo}
                className="border-divider bg-muted/20 rounded-xl border p-1.5"
              >
                <div className="px-1.5 pt-1 pb-1.5">
                  <p className="truncate text-tf-micro leading-snug font-semibold">{grupo.titulo}</p>
                  <p className="text-muted-foreground mt-0.5 text-tf-micro">
                    {grupo.items.length} oportunidades de este expediente
                  </p>
                </div>
                <div className="flex flex-col gap-2">
                  {grupo.items.map((pursuit) => tarjeta(pursuit, true))}
                </div>
              </section>
            ),
          )
        ) : (
          <PanelEmpty size="sm" hint={fase.vacio} />
        )}
      </div>
    </section>
  );
}
