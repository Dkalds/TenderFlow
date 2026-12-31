"use client";

/**
 * El embudo de «Resultados», dibujado como el río del que se desprenden las
 * retiradas y las perdidas: el ancho de cada brazo es cuántas oportunidades
 * lleva. La cuenta de cada uno va escrita al lado; el dibujo queda fuera del
 * árbol de accesibilidad.
 */
import * as React from "react";
import Link from "next/link";
import { Sitio } from "@/components/console/sitio";
import { MARCO } from "@/components/layout/marco";
import { Pista } from "@/components/ui/pista";
import { useValoresAnimados } from "@/hooks/use-valores-animados";
import { cn, formatNumber } from "@/lib/utils";
import type { Embudo } from "../../_lib/embudo";
import {
  ALTO_MOVIL,
  BOCA,
  type Brazos,
  brazosDe,
  LIENZO_RESULTADOS,
  marResultados,
  marResultadosMovil,
  rioResultados,
  rioResultadosMovil,
  ROTULO_MOVIL_X,
  sitioDePresentadas,
  SITIOS,
  SITIOS_MOVIL,
} from "../../_lib/rio-resultados";
import type { CausaCierre } from "./por-que";

const LISTA = "Dónde ha acabado cada oportunidad";

function useBrazos(embudo: Embudo, lienzo: "ancho" | "movil"): Brazos {
  const { enJuego, esperan, ganadas, perdidas, retiradas } = brazosDe(embudo, lienzo);
  const pintados = useValoresAnimados([enJuego, esperan, ganadas, perdidas, retiradas]);
  return {
    enJuego: pintados[0],
    esperan: pintados[1],
    ganadas: pintados[2],
    perdidas: pintados[3],
    retiradas: pintados[4],
  };
}

/** El embudo no inventa una base: los dos números salen del mismo periodo y cuentan lo mismo. */
function tasa(parte: number, total: number, de: string): string | null {
  return total > 0 ? `${Math.round((parte / total) * 100)} % de las ${de}` : null;
}

const conversionDe = (e: Embudo) => ({
  presentadas: tasa(e.presentadas, e.identificadas, "identificadas"),
  ganadas: tasa(e.ganadas, e.presentadas, "presentadas"),
});

const desiertasDe = ({ desiertas }: Embudo) =>
  desiertas ? `y ${formatNumber(desiertas)} ${desiertas === 1 ? "desierta" : "desiertas"}` : null;

const esperaN = (n: number) => (n === 1 ? "Espera" : "Esperan");

function Cuenta({ n, titulo, detalle }: { n: number; titulo: string; detalle?: string | null }) {
  return (
    <>
      <span className="tf-tnum font-display text-tf-hero font-semibold">{formatNumber(n)}</span>{" "}
      <span className="text-left leading-tight whitespace-nowrap">
        <span className="text-tf-body block font-semibold">{titulo}</span>
        {detalle ? <span className="text-tf-meta block"> {detalle}</span> : null}
      </span>
    </>
  );
}

/** El trazo se apaga hacia la punta: esa agua no llega al mar. */
function SeHunde({ id, x1, x2, desde, clase }: { id: string; x1: number; x2: number; desde: number; clase: string }) {
  return (
    <linearGradient id={id} gradientUnits="userSpaceOnUse" x1={x1} x2={x2} y1="0" y2="0" className={clase}>
      <stop offset={desde} stopColor="currentColor" />
      <stop offset="1" stopColor="currentColor" stopOpacity="0" />
    </linearGradient>
  );
}

interface CapasDelRio {
  mar: string;
  marHondo: string;
  /** Lo que llega a algún sitio, de atrás adelante. */
  brazos: readonly string[];
  hundidos: readonly { d: string; x1: number; x2: number; desde: number }[];
  hondo?: readonly string[];
}

function Trazados({ mar, marHondo, brazos, hundidos, hondo = [] }: CapasDelRio) {
  const id = React.useId();
  const orilla = { fill: "none", strokeWidth: 4, strokeLinejoin: "round", vectorEffect: "non-scaling-stroke" } as const;
  return (
    <>
      <defs>
        {hundidos.map(({ x1, x2, desde }, i) => (
          <React.Fragment key={x1}>
            <SeHunde id={`${id}-borde-${i}`} x1={x1} x2={x2} desde={desde} clase="text-orilla" />
            <SeHunde id={`${id}-agua-${i}`} x1={x1} x2={x2} desde={desde} clase="text-rio-1" />
          </React.Fragment>
        ))}
      </defs>
      {[mar, ...brazos].map((d, i) => (d ? <path key={i} d={d} className="stroke-orilla" {...orilla} /> : null))}
      {hundidos.map(({ d }, i) => (d ? <path key={i} d={d} stroke={`url(#${id}-borde-${i})`} {...orilla} /> : null))}
      <path d={mar} className="fill-rio-1" />
      <path d={marHondo} className="fill-rio-2" />
      {hundidos.map(({ d }, i) => (d ? <path key={i} d={d} fill={`url(#${id}-agua-${i})`} /> : null))}
      {brazos.map((d, i) => (d ? <path key={i} d={d} className="fill-rio-1" /> : null))}
      {hondo.map((d, i) => (d ? <path key={i} d={d} className={i ? "fill-rio-3" : "fill-rio-2"} /> : null))}
    </>
  );
}

/** El rótulo de un brazo, en px del lienzo: como se estira, van en % de su caja. */
function Brazo({ en: { x, y }, children }: { en: { x: number; y: number }; children: React.ReactNode }) {
  return (
    <li>
      <Sitio x={`${(x / LIENZO_RESULTADOS.ancho) * 100}%`} y={`${(y / LIENZO_RESULTADOS.alto) * 100}%`}>
        {children}
      </Sitio>
    </li>
  );
}

const ROTULO = "pointer-events-auto flex -translate-y-1/2 items-center gap-2 rounded-md px-2.5 py-1.5";

/** Desde `xl`: de izquierda a derecha, hasta el mar. */
export function EmbudoAncho({
  embudo,
  causa,
  onCausa,
  children,
}: {
  embudo: Embudo;
  /** El reparto que se ve en su panel: las perdidas o las retiradas. */
  causa: CausaCierre;
  onCausa: (causa: CausaCierre) => void;
  /** La frase y las cifras. */
  children: React.ReactNode;
}) {
  const brazos = useBrazos(embudo, "ancho");
  const rio = rioResultados(brazos);
  const conversion = conversionDe(embudo);
  const boton = (cual: CausaCierre) => ({
    type: "button" as const,
    "aria-pressed": causa === cual,
    onClick: () => onCausa(cual),
    className: cn(
      ROTULO,
      "min-h-13 cursor-pointer transition-colors",
      causa === cual ? "bg-foreground/15" : "hover:bg-foreground/10",
    ),
  });

  return (
    <div className={cn(MARCO, "relative h-[29rem] flex-none overflow-hidden [@media(max-height:52rem)]:h-[23rem]")}>
      <svg
        aria-hidden="true"
        viewBox={`0 0 ${LIENZO_RESULTADOS.ancho} ${LIENZO_RESULTADOS.alto}`}
        preserveAspectRatio="none"
        className="absolute size-full"
      >
        <Trazados
          mar={marResultados()}
          marHondo={marResultados(24)}
          brazos={[rio.enJuego, rio.esperan, rio.tronco, rio.presentadas, rio.ganadas]}
          hundidos={[
            { d: rio.retiradas, x1: 470, x2: 742, desde: 0.25 },
            { d: rio.perdidas, x1: 860, x2: 1028, desde: 0.25 },
          ]}
          hondo={rio.hondo}
        />
      </svg>
      <div className="relative px-7 pt-3.5">{children}</div>
      <ul aria-label={LISTA}>
        <Brazo en={SITIOS.identificadas}>
          <span className={ROTULO}>
            <Cuenta n={embudo.identificadas} titulo="Identificadas" />
          </span>
        </Brazo>
        {embudo.enJuego ? (
          <Brazo en={SITIOS.enJuego}>
            <span className={ROTULO}>
              <Cuenta
                n={embudo.enJuego}
                titulo="Sin presentar"
                detalle={embudo.enJuego === 1 ? "sigue en juego" : "siguen en juego"}
              />
            </span>
          </Brazo>
        ) : null}
        {embudo.retiradas ? (
          <Brazo en={SITIOS.retiradas}>
            <button {...boton("retiradas")}>
              <Cuenta n={embudo.retiradas} titulo="Retiradas" />
            </button>
          </Brazo>
        ) : null}
        {embudo.presentadas ? (
          <Brazo en={sitioDePresentadas(brazos)}>
            <Pista contenido={conversion.presentadas}>
              <span className={ROTULO}>
                <Cuenta n={embudo.presentadas} titulo="Presentadas" />
                <span className="sr-only">, {conversion.presentadas}</span>
              </span>
            </Pista>
          </Brazo>
        ) : null}
        {embudo.esperan ? (
          <Brazo en={SITIOS.esperan}>
            <span className={ROTULO}>
              <Cuenta n={embudo.esperan} titulo={esperaN(embudo.esperan)} detalle="resultado" />
            </span>
          </Brazo>
        ) : null}
        {embudo.perdidas || embudo.desiertas ? (
          <Brazo en={SITIOS.perdidas}>
            <button {...boton("perdidas")}>
              <Cuenta n={embudo.perdidas} titulo="Perdidas" detalle={desiertasDe(embudo)} />
            </button>
          </Brazo>
        ) : null}
        <Brazo en={{ x: 0, y: BOCA }}>
          <Pista contenido={conversion.ganadas}>
            <Link
              href="/oportunidades?vista=cartera"
              className={cn(ROTULO, "hover:bg-foreground/10 mr-3 ml-auto min-h-13 transition-colors")}
            >
              <Cuenta n={embudo.ganadas} titulo="Ganadas" />
              {conversion.ganadas ? <span className="sr-only">, {conversion.ganadas}</span> : null}
            </Link>
          </Pista>
        </Brazo>
      </ul>
    </div>
  );
}

/** Por debajo de `xl` el río baja y los brazos salen a la derecha. */
export function EmbudoEstrecho({ embudo }: { embudo: Embudo }) {
  const rio = rioResultadosMovil(useBrazos(embudo, "movil"));
  const conversion = conversionDe(embudo); // Escritas: sin puntero no hay pista que abrir.
  const fila = (y: number, cuenta: React.ReactNode, x: number = ROTULO_MOVIL_X) => (
    <li>
      <Sitio x={x} y={y}>
        <span className="flex -translate-y-1/2 items-center gap-2">{cuenta}</span>
      </Sitio>
    </li>
  );
  return (
    <div className="relative overflow-hidden">
      <svg aria-hidden="true" width="100%" height={ALTO_MOVIL}>
        <Trazados
          mar={marResultadosMovil()}
          marHondo={marResultadosMovil(24)}
          brazos={[rio.enJuego, rio.esperan, rio.tronco, rio.presentadas, rio.ganadas]}
          hundidos={[
            { d: rio.retiradas, x1: 90, x2: 206, desde: 0.15 },
            { d: rio.perdidas, x1: 89, x2: 205, desde: 0.15 },
          ]}
        />
      </svg>
      <ul aria-label={LISTA}>
        <li className="absolute top-3 left-8">
          <span className="tf-tnum font-display text-tf-hero block font-semibold">
            {formatNumber(embudo.identificadas)}
          </span>{" "}
          <span className="text-tf-body font-semibold">Identificadas</span>
        </li>
        {embudo.enJuego ? fila(SITIOS_MOVIL.enJuego, <Cuenta n={embudo.enJuego} titulo="Sin presentar" />) : null}
        {embudo.retiradas ? fila(SITIOS_MOVIL.retiradas, <Cuenta n={embudo.retiradas} titulo="Retiradas" />) : null}
        {embudo.presentadas
          ? fila(
              SITIOS_MOVIL.presentadas,
              <Cuenta n={embudo.presentadas} titulo="Presentadas" detalle={conversion.presentadas} />,
              rio.orilla + 14,
            )
          : null}
        {embudo.esperan
          ? fila(
              SITIOS_MOVIL.esperan,
              <Cuenta n={embudo.esperan} titulo={esperaN(embudo.esperan)} detalle="resultado" />,
            )
          : null}
        {embudo.perdidas || embudo.desiertas
          ? fila(SITIOS_MOVIL.perdidas, <Cuenta n={embudo.perdidas} titulo="Perdidas" detalle={desiertasDe(embudo)} />)
          : null}
        <li className="absolute bottom-2 left-6">
          <Link href="/oportunidades?vista=cartera" className="flex min-h-13 items-center gap-2 rounded-md px-2.5">
            <Cuenta n={embudo.ganadas} titulo="Ganadas" detalle={conversion.ganadas} />
          </Link>
        </li>
      </ul>
    </div>
  );
}
