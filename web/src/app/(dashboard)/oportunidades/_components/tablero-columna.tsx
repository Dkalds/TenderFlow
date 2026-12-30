"use client";

import * as React from "react";
import { BarraPct } from "@/components/console/dibujos";
import { PanelEmpty } from "@/components/console/panel";
import { PursuitCard } from "@/components/pursuits/pursuit-card";
import { Pista } from "@/components/ui/pista";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import type { EtiquetaAplicada } from "@/hooks/use-etiquetas";
import { agruparPorExpediente, type Fase, type FaseKey, type ImporteFase } from "../_lib/fases";
import { MoverMenu } from "./mover-menu";
import { TarjetaEsqueleto } from "./tablero-esqueleto";

/**
 * Una columna del tablero: su cabecera y su zona de soltado.
 *
 * La cabecera dice cuántas hay y cuánto se licita en ellas, con una barra
 * sobre la fase de más importe: el tablero se lee como un embudo. El importe
 * llega sumado de `/pursuits/metrics` (`oportunidades_por_estado`) y nunca se
 * suma de las tarjetas: el listado viene paginado. Con filtros no se pinta,
 * porque esa cifra es la de toda la organización y no la de lo que se ve.
 *
 * En escritorio la cabecera cabe en una línea y la descripción de la fase queda
 * de pista. En móvil el nombre y el recuento ya van en el selector de fase, así
 * que ahí lo que se lee es la descripción.
 *
 * `plegada` deja la columna en un carril estrecho, que sigue siendo zona de
 * soltado. Solo existe desde `md`: en móvil se ve una fase cada vez y no hay
 * nada que ahorrar.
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
  elegidaEnMovil,
  plegada = false,
  onPlegar,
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
  /** En móvil solo se pinta la fase que marca el selector. */
  elegidaEnMovil: boolean;
  plegada?: boolean;
  /** Sin él, la columna no se pliega. */
  onPlegar?: (plegada: boolean) => void;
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
          cerrada ? undefined : <MoverMenu pursuit={pursuit} onMover={(destino) => onMover(pursuit, destino)} />
        }
      />
    );
  };

  const arrastrandoAjena = arrastrandoId != null && !aceptaSoltar;

  const refCarril = React.useRef<HTMLButtonElement>(null);
  const refPlegar = React.useRef<HTMLButtonElement>(null);
  // Al plegar o desplegar desaparece el botón pulsado: el foco pasa al que
  // deshace lo mismo, no al principio de la página.
  const plegar = (siguiente: boolean) => {
    onPlegar?.(siguiente);
    queueMicrotask(() => (siguiente ? refCarril : refPlegar).current?.focus());
  };

  const zona = {
    onDragOver: (event: React.DragEvent) => {
      // Sin `preventDefault` el navegador no considera la zona soltable y
      // el `drop` no llega nunca: es justo lo que se quiere donde el flujo
      // no deja llevar la tarjeta.
      if (!aceptaSoltar) return;
      event.preventDefault();
      onSobrevolar();
    },
    onDragLeave: (event: React.DragEvent) => {
      // `dragleave` también salta al pasar de la zona a una tarjeta suya:
      // eso no es salir, y apagar la columna para volver a encenderla en el
      // siguiente `dragover` hacía parpadear el resalte y re-renderizaba el
      // tablero entero en cada cruce.
      const destino = event.relatedTarget;
      if (destino instanceof Node && event.currentTarget.contains(destino)) return;
      onSalir();
    },
    onDrop: (event: React.DragEvent) => {
      event.preventDefault();
      if (aceptaSoltar) onSoltarEnColumna();
    },
  };

  const superficie = cn(
    "transition-[background-color,opacity] duration-150 ease-out",
    // En móvil no hay columnas que separar: se ve una fase cada vez.
    activa ? "bg-primary-hover" : "md:bg-muted/50",
    arrastrandoAjena && "opacity-55",
  );

  const columna = (
    <section
      aria-label={fase.titulo}
      className={cn(
        "flex min-h-0 min-w-0 flex-1 flex-col md:min-w-56 md:rounded-xl",
        superficie,
        !elegidaEnMovil && "max-md:hidden",
        plegada && "md:hidden",
      )}
    >
      <div className="flex-none px-4 pt-3 pb-1 md:px-3 md:pb-2">
        <div className="text-tf-meta flex items-baseline gap-1.5">
          <Pista contenido={fase.descripcion}>
            <h2 className="text-tf-body min-w-0 truncate font-semibold max-md:sr-only">{fase.titulo}</h2>
          </Pista>
          <span className="text-muted-foreground tf-tnum text-tf-body max-md:hidden">
            {cargando ? null : items.length}
          </span>
          <p className="text-muted-foreground md:sr-only">{fase.descripcion}</p>
          <div className="flex-1" />
          {importe && importe.valor > 0 ? (
            <Pista contenido={detalleImporte(importe)}>
              <p className="text-muted-foreground tf-tnum flex-none font-medium">
                {formatCompactCurrency(importe.valor)}
                <span className="sr-only"> {detalleImporte(importe)}</span>
              </p>
            </Pista>
          ) : null}
          {onPlegar ? (
            <button
              ref={refPlegar}
              type="button"
              aria-expanded="true"
              aria-label={`Plegar ${fase.titulo}`}
              onClick={() => plegar(true)}
              className="tf-pressable diana-tactil text-primary -my-1 min-h-6 flex-none font-semibold hover:underline max-md:hidden"
            >
              Plegar
            </button>
          ) : null}
        </div>
        {/* El hueco existe aunque la fase no tenga cifra: si no, las tarjetas de
            esa columna empezarían más arriba que las de al lado. */}
        <div className="mt-1.5 h-1 max-md:hidden">
          {importe && importe.valor > 0 ? <BarraPct pct={importe.pct} className="block h-1" /> : null}
        </div>
      </div>

      {/* Zona de soltado sin rol ni foco: arrastrar es un atajo de puntero sobre
          lo que el teclado ya tiene entero en el menú «Mover a» de cada tarjeta. */}
      <div
        {...zona}
        className={cn(
          "relative flex min-h-0 flex-1 flex-col gap-2 px-4 pt-2 pb-4 md:overflow-y-auto md:px-2 md:pt-1 md:pb-2",
          activa && "ring-primary-line-strong rounded-xl ring-1 ring-inset",
        )}
      >
        {cargando ? (
          <>
            <TarjetaEsqueleto />
            <TarjetaEsqueleto />
          </>
        ) : items.length ? (
          agruparPorExpediente(items).map((grupo) =>
            grupo.items.length === 1 ? (
              tarjeta(grupo.items[0], false)
            ) : (
              <section
                key={grupo.licitacionId}
                aria-label={grupo.titulo}
                className="border-divider rounded-xl border border-dashed p-1.5"
              >
                <div className="px-1.5 pt-1 pb-2">
                  <p className="text-tf-micro truncate leading-snug font-semibold">{grupo.titulo}</p>
                  <p className="text-muted-foreground text-tf-micro mt-0.5">
                    {grupo.items.length} oportunidades de este expediente
                  </p>
                </div>
                <div className="flex flex-col gap-2">{grupo.items.map((pursuit) => tarjeta(pursuit, true))}</div>
              </section>
            ),
          )
        ) : (
          <PanelEmpty size="sm" hint={fase.vacio} />
        )}
      </div>
    </section>
  );

  if (!plegada) return columna;
  return (
    <>
      <button
        ref={refCarril}
        type="button"
        aria-expanded="false"
        aria-label={cargando ? fase.titulo : `${fase.titulo}, ${formatNumber(items.length)}`}
        onClick={() => plegar(false)}
        {...zona}
        className={cn(
          superficie,
          "text-tf-meta text-muted-foreground hover:text-foreground flex w-11 flex-none flex-col items-center gap-2 rounded-xl py-3 font-semibold max-md:hidden",
        )}
      >
        <span className="tf-tnum">{cargando ? null : items.length}</span>
        <span className="[writing-mode:vertical-rl]">{fase.titulo}</span>
      </button>
      {columna}
    </>
  );
}

function detalleImporte({ sinImporte }: ImporteFase): string {
  return `en licitación${sinImporte > 0 ? `, ${formatNumber(sinImporte)} sin importe` : ""}`;
}
