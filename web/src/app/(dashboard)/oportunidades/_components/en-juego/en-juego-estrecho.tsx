"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowRight, ChevronRight } from "lucide-react";
import { MARCO } from "@/components/layout/marco";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { GO_NO_GO } from "../../_lib/en-juego";
import { FASES, FASES_ABIERTAS, type Fase } from "../../_lib/fases";
import {
  anchosDelRioMovil,
  HONDO_MAR,
  marMovil,
  orillasMovil,
  TOPE_BOYAS,
  TRAMO_MOVIL,
  tramoMovil,
} from "../../_lib/rio";
import type { DatosEnJuego } from "../tablero-view";
import type { Boya } from "./rio-dibujo";
import { TarjetaOportunidad } from "./tarjeta-oportunidad";
import { Cifras, Titular } from "./titular";

/** El texto y los controles sobre el marco, sin su fondo: debajo va el río o el mar. */
const SOBRE_MARCO = cn(MARCO, "bg-transparent");
const FILA_FASE = "flex min-h-22 w-full cursor-pointer items-center gap-3 rounded-md text-left active:opacity-60";

/** Por debajo de `xl` el río baja: cada fase es un tramo que se abre y enseña sus tarjetas. */
export function EnJuegoEstrecho({ datos, children }: { datos: DatosEnJuego; children?: React.ReactNode }) {
  const { enJuego, metrics, plazo, porFase, filtrando, irAFase, etiquetasPorId, tablero } = datos;
  const espera = Boolean(enJuego?.esperan);
  const anchos = anchosDelRioMovil([
    ...(enJuego?.fases.map((fase) => fase.importe) ?? [0, 0, 0, 0, 0]),
    metrics?.awarded_amount_eur ?? 0,
  ]);
  // Mientras no se toque, abierta la decisión, que es lo que espera por alguien;
  // sin ninguna, la primera fase que tenga algo.
  const abierta =
    datos.foco === undefined
      ? (["go_no_go", ...FASES_ABIERTAS.map(({ key }) => key)] as const).find((key) => porFase.get(key)?.length)
      : datos.foco;
  const cerradas = porFase.get("cerrada") ?? [];

  const tarjetas = (items: readonly Pursuit[], conBoya: boolean) => (
    <ul className="grid gap-3 pb-5 sm:grid-cols-[repeat(auto-fill,minmax(16rem,1fr))]">
      {items.map((pursuit) => (
        <li key={pursuit.id} className="relative">
          {conBoya ? (
            <span
              aria-hidden="true"
              className={cn(
                "border-rail absolute top-7 -left-[4.0625rem] size-4.5 rounded-full border-2 sm:hidden",
                datos.boyaDe(pursuit).urgente ? "bg-sol" : "bg-rail-foreground",
              )}
            />
          ) : null}
          <TarjetaOportunidad pursuit={pursuit} etiquetas={etiquetasPorId[String(pursuit.id)]} tablero={tablero} />
        </li>
      ))}
    </ul>
  );

  return (
    <div className="bg-rail flex min-h-full flex-col">
      <div className={cn(MARCO, "space-y-3 px-4 pt-4 pb-2 md:px-6")}>
        <Titular enJuego={enJuego} plazo={plazo} onDecidir={datos.decidir} onReintentar={datos.recargarCifras} />
        {enJuego && metrics ? <Cifras enJuego={enJuego} metrics={metrics} /> : null}
      </div>
      {datos.aviso ? <div className="bg-background">{datos.aviso}</div> : null}

      {children ?? (
        <>
          {FASES_ABIERTAS.map((fase, i) => {
            const items = porFase.get(fase.key) ?? [];
            const cuenta = enJuego?.fases[i];
            return (
              <Tramo
                key={fase.key}
                fase={fase}
                indice={i}
                anchos={anchos}
                boyas={items.map(datos.boyaDe)}
                n={filtrando ? items.length : cuenta?.n}
                detalle={
                  filtrando && cuenta
                    ? `de ${formatNumber(cuenta.n)}`
                    : cuenta?.importe
                      ? formatCompactCurrency(cuenta.importe)
                      : null
                }
                espera={espera && fase.key === "go_no_go"}
                abierta={abierta === fase.key}
                onAbrir={() => irAFase(abierta === fase.key ? null : fase.key)}
              >
                {items.length ? tarjetas(items, true) : <Vacio>{datos.vacioDe(fase)}</Vacio>}
              </Tramo>
            );
          })}
          <Mar datos={datos} anchos={anchos} abierta={abierta === "cerrada"}>
            {cerradas.length ? tarjetas(cerradas, false) : <Vacio>{datos.vacioDe(FASES.at(-1)!)}</Vacio>}
          </Mar>
        </>
      )}
    </div>
  );
}

function Vacio({ children }: { children: string }) {
  return <p className="text-tf-body text-rail-muted pb-5">{children}</p>;
}

function Tramo({
  fase,
  indice,
  anchos,
  boyas,
  n,
  detalle,
  espera,
  abierta,
  onAbrir,
  children,
}: {
  fase: Fase;
  indice: number;
  anchos: readonly number[];
  boyas: readonly Boya[];
  /** Sin las métricas no se sabe: un 0 lo afirmaría. */
  n: number | undefined;
  detalle: string | null;
  espera: boolean;
  abierta: boolean;
  onAbrir: () => void;
  children: React.ReactNode;
}) {
  const decision = fase.key === "go_no_go";
  return (
    <section
      id={`fase-${fase.key}`}
      aria-label={fase.titulo}
      className="relative grid scroll-mt-2 grid-cols-[7rem_minmax(0,1fr)]"
    >
      <div aria-hidden="true" className="relative">
        <svg
          viewBox={`0 0 ${TRAMO_MOVIL.ancho} ${TRAMO_MOVIL.alto}`}
          preserveAspectRatio="none"
          className="absolute size-full"
        >
          <path d={tramoMovil(anchos, indice)} className="fill-rio-1" />
          <path d={tramoMovil(anchos, indice, HONDO_MAR)} className="fill-rio-2" />
          <path d={tramoMovil(anchos, indice, 26)} className="fill-rio-3" />
          <path
            d={orillasMovil(anchos, indice)}
            fill="none"
            className={espera ? "stroke-sol" : "stroke-orilla"}
            strokeWidth="2"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        {abierta ? null : (
          <span className="absolute inset-x-0 top-0 flex h-22 flex-col items-center justify-center gap-1">
            {boyas.slice(0, TOPE_BOYAS / 2).map((boya) => (
              <span
                key={boya.id}
                className={cn(
                  "border-rail size-3 rounded-full border-2",
                  boya.urgente ? "bg-sol" : "bg-rail-foreground",
                )}
              />
            ))}
          </span>
        )}
      </div>

      <div className="min-w-0 pr-4 md:pr-6">
        <h3 className={SOBRE_MARCO}>
          <button type="button" aria-expanded={abierta} onClick={onAbrir} className={FILA_FASE}>
            {n == null ? null : (
              <span className={cn("tf-tnum font-display text-tf-hero min-w-7 font-semibold", espera && "text-sol")}>
                {formatNumber(n)}
              </span>
            )}{" "}
            <span className="min-w-0 flex-1">
              <span className="text-tf-lede block">{fase.titulo}</span>{" "}
              {detalle ? <span className="tf-tnum text-tf-body block font-normal">{detalle}</span> : null}
            </span>
            <ChevronRight
              className={cn("size-5 flex-none transition-transform", abierta && "rotate-90")}
              aria-hidden="true"
            />
          </button>
        </h3>
        {abierta ? children : null}
      </div>

      {decision ? (
        <div aria-hidden="true" className="absolute inset-x-1 bottom-0 z-[1] flex translate-y-1/2 items-center gap-2">
          <span className={cn("h-1.5 w-26 flex-none rounded-sm", espera ? "bg-sol" : "bg-orilla")} />
          <span className={cn("font-display text-tf-body font-semibold", espera ? "text-sol" : "text-orilla")}>
            {GO_NO_GO}
          </span>
        </div>
      ) : null}
    </section>
  );
}

/** Lo que ya salió del cauce: las ganadas, en el mar, y el resto, que se abre aquí mismo. */
function Mar({
  datos: { enJuego, metrics, irAFase },
  anchos,
  abierta,
  children,
}: {
  datos: DatosEnJuego;
  anchos: readonly number[];
  abierta: boolean;
  children: React.ReactNode;
}) {
  return (
    <section aria-label="Cerradas" id="fase-cerrada" className="relative flex-1 overflow-hidden">
      <svg aria-hidden="true" className="absolute inset-x-0 top-0 h-50 w-full">
        <path d={marMovil(anchos)} className="fill-rio-1 stroke-orilla" strokeWidth="2" />
        <path d={marMovil(anchos, HONDO_MAR)} className="fill-rio-2" />
      </svg>
      <div aria-hidden="true" className="bg-rio-2 absolute inset-x-0 top-45 bottom-0" />
      <div className="relative px-4 pt-16 pb-4 md:px-6">
        <div className={SOBRE_MARCO}>
          <Link
            href="/oportunidades?vista=cartera"
            className="flex min-h-13 items-center gap-3 rounded-md active:opacity-60"
          >
            {enJuego ? (
              <span className="tf-tnum font-display text-tf-hero font-semibold">{formatNumber(enJuego.ganadas)}</span>
            ) : null}{" "}
            <span className="flex-1">
              <span className="text-tf-lede block">Ganadas</span>{" "}
              {metrics?.awarded_amount_eur ? (
                <span className="tf-tnum text-tf-body block">{formatCompactCurrency(metrics.awarded_amount_eur)}</span>
              ) : null}
            </span>
            <ArrowRight className="size-5 flex-none" aria-hidden="true" />
          </Link>
          <h3>
            <button
              type="button"
              aria-expanded={abierta}
              onClick={() => irAFase(abierta ? null : "cerrada")}
              className="text-tf-body flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-md text-left active:opacity-60"
            >
              {/* La lista trae todas las cerradas, también las ganadas de arriba. */}
              <span className="flex-1">
                <span className="text-tf-lede block">Cerradas</span>{" "}
                {enJuego ? (
                  <span className="block font-normal">
                    {`${formatNumber(enJuego.perdidas)} ${enJuego.perdidas === 1 ? "perdida" : "perdidas"} y ${formatNumber(enJuego.retiradas)} ${enJuego.retiradas === 1 ? "retirada" : "retiradas"}`}
                  </span>
                ) : null}
              </span>
              <ChevronRight
                className={cn("size-5 flex-none transition-transform", abierta && "rotate-90")}
                aria-hidden="true"
              />
            </button>
          </h3>
        </div>
        {abierta ? <div className="pt-2">{children}</div> : null}
      </div>
    </section>
  );
}
