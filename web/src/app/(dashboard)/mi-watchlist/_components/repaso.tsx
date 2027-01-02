"use client";

/**
 * Lo que toca: una licitación cada vez, con lo justo para decidir, y las que
 * vienen detrás. Abrirla, guardarla, posponerla o descartarla pasa sola a la siguiente.
 */

import Link from "next/link";
import { useState } from "react";
import type * as React from "react";
import { Clock, X } from "lucide-react";
import { PanelTitle, ROTULO_DATO, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { diaYMes, LosetaFecha } from "@/components/pursuits/pursuit-piezas";
import { cuandoToca, plazoEnFrase } from "@/components/pursuits/pursuit-presenters";
import { SeguirBoton } from "@/components/seguir-boton";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button, buttonVariants } from "@/components/ui/button";
import type { Pursuit } from "@/hooks/use-pursuits";
import { ICONO_ENTIDAD } from "@/lib/iconos";
import { DIAS_POSPONER } from "@/lib/radar-alertas";
import { cn, daysLeft, formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";
import { useAccionesResultado } from "../_hooks/use-acciones-resultado";
import { esReciente, llegoTarde, type ResultadoCombinado } from "../_hooks/watchlist-matches";
import { ccaaLabel } from "../_hooks/watchlist-rule-options";

const EN_COLA = 5;

const enfocar = (nodo: HTMLElement | null) => nodo?.focus();

export function Repaso({
  ref,
  elegida,
  cola,
  origen,
  enJuego,
  discreto = false,
  onElegir,
  onVigilarMas,
}: {
  /** Adónde lleva «Repasar». */
  ref: React.Ref<HTMLElement>;
  /** La que está sobre la mesa; sin ninguna, está todo mirado. */
  elegida: ResultadoCombinado | undefined;
  /** Las que esperan, en su orden. */
  cola: readonly ResultadoCombinado[];
  /** Los nombres de las reglas que la trajeron. */
  origen: (fila: ResultadoCombinado) => string;
  enJuego: ReadonlyMap<string, Pursuit["id"]>;
  /** Sin nada que mirar no ocupa sitio, salvo que se acabe de mirar lo último. */
  discreto?: boolean;
  onElegir: (id: string | undefined) => void;
  onVigilarMas: () => void;
}) {
  const despues = cola.filter((fila) => fila !== elegida);
  const [resuelta, setResuelta] = useState(false);
  if (discreto && !elegida && !resuelta) return null;
  return (
    <section
      ref={ref}
      tabIndex={-1}
      aria-label="Por mirar"
      className={cn(
        "scroll-mt-4 rounded-xl",
        despues.length > 0 && "grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]",
      )}
    >
      {elegida ? (
        <Ficha
          fila={elegida}
          puesto={cola.indexOf(elegida) + 1}
          deCuantas={cola.length}
          origen={origen(elegida)}
          pursuit={enJuego.get(elegida.id_externo)}
          onHecho={() => {
            setResuelta(true);
            onElegir(undefined);
          }}
        />
      ) : (
        <div className={cn(SUPERFICIE_PANEL, "flex flex-wrap items-center justify-between gap-x-6 gap-y-3 p-5")}>
          <div>
            {/* La última resuelta se va con el botón que tenía el foco. */}
            <h2
              ref={resuelta ? enfocar : undefined}
              tabIndex={-1}
              className="font-display text-tf-title font-semibold outline-none"
            >
              {resuelta ? "Todo mirado" : "Nada nuevo por mirar"}
            </h2>
            <p className="text-tf-body text-muted-foreground mt-1 text-pretty">
              Volvemos a mirar en menos de 4 horas. Lo que entre aparecerá aquí.
            </p>
          </div>
          <Button variant="outline" onClick={onVigilarMas}>
            Vigilar algo más
          </Button>
        </div>
      )}
      {despues.length > 0 && (
        <div className={cn(SUPERFICIE_PANEL, "p-4")}>
          <PanelTitle as="h2" title="Después" className="mb-1.5" />
          <ul className="-mx-2">
            {despues.slice(0, EN_COLA).map((fila) => (
              <EnCola key={fila.id_externo} fila={fila} origen={origen(fila)} onElegir={onElegir} />
            ))}
          </ul>
          {despues.length > EN_COLA && (
            <p className="text-tf-meta text-muted-foreground mt-1">Y {formatNumber(despues.length - EN_COLA)} más</p>
          )}
        </div>
      )}
    </section>
  );
}

function Ficha({
  fila,
  puesto,
  deCuantas,
  origen,
  pursuit,
  onHecho,
}: {
  fila: ResultadoCombinado;
  /** Cero si no espera: se ha llegado a ella pulsando su punto. */
  puesto: number;
  deCuantas: number;
  origen: string;
  pursuit: Pursuit["id"] | undefined;
  onHecho: () => void;
}) {
  const { puede, abrir, abriendo, descartar, posponer } = useAccionesResultado();
  const titulo = fila.titulo ?? fila.id_externo;
  const dias = daysLeft(fila.fecha_limite);
  const publicada = daysLeft(fila.fecha_publicacion);
  const llegada = llegoTarde(fila) ? daysLeft(fila.primera_extraccion) : null;
  const pospuesta = esReciente(fila.pospuestaHasta) ? daysLeft(fila.pospuestaHasta) : null;
  return (
    <article className={cn(SUPERFICIE_PANEL, "flex flex-col p-4 md:p-5")}>
      {/* Al pasar a la siguiente, el lector de pantalla oye cuál es. */}
      <div aria-live="polite" className="flex items-start gap-4 max-sm:flex-col">
        <LosetaFecha fecha={fila.fecha_limite} grande />
        <div className="min-w-0">
          {puesto > 0 && (
            <p className="bg-sol text-sol-foreground text-tf-meta mb-1.5 w-fit rounded-md px-2 py-0.5 font-semibold">
              {deCuantas === 1 ? "Por mirar" : `${puesto} de ${formatNumber(deCuantas)} por mirar`}
            </p>
          )}
          <h2 className="font-display text-tf-title md:text-tf-display leading-tight font-semibold text-balance">
            <EnlaceFicha idExterno={fila.id_externo} className="line-clamp-3 hover:underline">
              <TituloLicitacion titulo={titulo} />
            </EnlaceFicha>
          </h2>
          {fila.organo_contratacion && <p className="text-tf-lede mt-1 font-normal">{fila.organo_contratacion}</p>}
        </div>
      </div>
      <dl className="mt-4 mb-5 flex flex-wrap gap-x-9 gap-y-3">
        <Dato rotulo="Importe">
          <span className="tf-tnum font-display text-tf-title">
            {fila.importe == null ? "Sin importe" : formatCurrency(fila.importe)}
          </span>
        </Dato>
        <Dato rotulo="Plazo">{dias === null ? "Sin fecha límite" : plazoEnFrase(dias)}</Dato>
        {fila.ccaa && <Dato rotulo="Dónde">{ccaaLabel(fila.ccaa)}</Dato>}
        {origen && <Dato rotulo={fila.reglas.length > 1 ? "Reglas" : "Regla"}>{origen}</Dato>}
        {publicada !== null && <Dato rotulo="Publicada">{cuandoToca(publicada)}</Dato>}
        {llegada !== null && <Dato rotulo="Llegada a Outvey">{cuandoToca(llegada)}</Dato>}
        {pospuesta !== null && <Dato rotulo="Pospuesta hasta">{cuandoToca(pospuesta)}</Dato>}
      </dl>
      <div className="mt-auto flex flex-wrap gap-2">
        {pursuit === undefined ? (
          puede && (
            <Button disabled={abriendo} onClick={() => abrir(fila)}>
              <ICONO_ENTIDAD.oportunidad aria-hidden="true" />
              Abrir oportunidad
            </Button>
          )
        ) : (
          <Link href={`/oportunidades/${pursuit}`} className={buttonVariants({ variant: "tinted" })}>
            <ICONO_ENTIDAD.oportunidad aria-hidden="true" />
            En juego
          </Link>
        )}
        <SeguirBoton
          targetType="licitacion"
          targetId={fila.id_externo}
          icono="estrella"
          nombreAccesible="visible"
          textos={{ seguir: "Guardar", siguiendo: "Guardada" }}
          clases={{ base: buttonVariants({ variant: "outline" }), activo: "text-primary", inactivo: "" }}
          onAlternar={(guardada) => guardada && onHecho()}
        />
        {/* Si cierra antes, volvería cuando ya no hay nada que hacer. */}
        {puede && (dias === null || dias > DIAS_POSPONER) && (
          <Button
            variant="outline"
            onClick={() => {
              void posponer(fila);
              onHecho();
            }}
          >
            <Clock aria-hidden="true" />
            Posponer {DIAS_POSPONER} días
          </Button>
        )}
        {puede && (
          <Button
            variant="outline"
            onClick={() => {
              void descartar(fila);
              onHecho();
            }}
          >
            <X aria-hidden="true" />
            Descartar
          </Button>
        )}
      </div>
    </article>
  );
}

function Dato({ rotulo, children }: { rotulo: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col">
      <dt className={ROTULO_DATO}>{rotulo}</dt>
      <dd className="text-tf-lede mt-auto font-medium first-letter:uppercase">{children}</dd>
    </div>
  );
}

function EnCola({
  fila,
  origen,
  onElegir,
}: {
  fila: ResultadoCombinado;
  origen: string;
  onElegir: (id: string) => void;
}) {
  const limite = fila.fecha_limite && diaYMes(fila.fecha_limite);
  return (
    <li>
      <button
        type="button"
        onClick={() => onElegir(fila.id_externo)}
        className="hover:bg-accent flex w-full cursor-pointer items-center gap-3 rounded-md px-2 py-1.5 text-left transition-colors"
      >
        {/* El sol sobre claro lleva filete: solo, no llega a 3:1. */}
        <span aria-hidden="true" className="bg-sol border-sol-foreground/50 size-2.5 flex-none rounded-full border" />
        <span className="min-w-0 flex-1 leading-tight">
          <span className="text-tf-body block truncate font-semibold">
            {fila.organo_contratacion ?? fila.titulo ?? fila.id_externo}
          </span>
          <span className="text-tf-meta text-muted-foreground block truncate">
            {[origen, limite ? `${limite.dia} ${limite.mes}` : "sin fecha"].filter(Boolean).join(", ")}
          </span>
        </span>
        <span className="tf-tnum text-tf-meta flex-none font-medium">
          {fila.importe == null ? "Sin importe" : formatCompactCurrency(fila.importe)}
        </span>
      </button>
    </li>
  );
}
