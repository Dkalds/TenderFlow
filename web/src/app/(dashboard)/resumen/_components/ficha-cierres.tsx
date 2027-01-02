"use client";

import { useRef } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useScopedHref } from "@/lib/filters";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, EMPTY, formatCompactCurrency, formatDia, formatNumber } from "@/lib/utils";
import { useCierres } from "../_hooks/use-cierres";
import { SIN_ORGANO, type DiaDeCierres } from "../_lib/cierres";
import type { Tramo } from "../_lib/plano";
import { tramoEnPalabras } from "../_lib/rotulos";
import { EnlaceFicha } from "./ficha";

/** Las de más importe de un día, que caben sin desplazar la ficha. */
const FILAS = 3;
const FILA = "border-divider hover:text-primary flex min-h-9 w-full items-center gap-3 border-t text-left @4xl:min-h-8";
/** Qué se compra y, debajo, quién y por cuánto. */
const FILA_MAYOR = "border-divider hover:text-primary flex min-h-13 w-full flex-col justify-center border-t";
const mayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);
export const cuantas = (n: number) =>
  n === 0 ? "Ninguna cierra" : n === 1 ? "1 cierra" : `${formatNumber(n)} cierran`;

function Flecha({
  icono: Icono,
  nombre,
  a,
  onIr,
}: {
  icono: typeof ChevronLeft;
  nombre: string;
  a?: DiaDeCierres;
  onIr: (dia: number) => void;
}) {
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={nombre}
      // `aria-disabled` y no `disabled`: al llegar al último día el foco se quedaría sin sitio.
      aria-disabled={!a}
      onClick={() => a && onIr(a.dia)}
      className="text-primary aria-disabled:text-muted-foreground aria-disabled:cursor-default aria-disabled:bg-transparent aria-disabled:opacity-50"
    >
      <Icono aria-hidden="true" />
    </Button>
  );
}

/**
 * Los días con cierres, uno a uno, desde lo que enseñe la ficha: sin ratón, los puntos
 * del mapa no se pueden pulsar. Van fuera de cada ficha para que, al pasar de una
 * licitación a un día, el foco siga en la flecha.
 */
export function Flechas({
  de,
  a,
  dias,
  onIr,
}: {
  /** El primer y el último día que enseña la ficha. */
  de: number;
  a: number;
  /** Los días con cierres, en orden. */
  dias: readonly DiaDeCierres[];
  onIr: (dia: number) => void;
}) {
  return (
    <div className="float-right -mt-1.5 -mr-2.5 flex">
      <Flecha icono={ChevronLeft} nombre="Día anterior con cierres" a={dias.findLast((d) => d.dia < de)} onIr={onIr} />
      <Flecha icono={ChevronRight} nombre="Día siguiente con cierres" a={dias.find((d) => d.dia > a)} onIr={onIr} />
    </div>
  );
}

/** Las de más importe de un día. */
function Mayores({ fecha, cierran, onReintentar }: { fecha: string; cierran: number; onReintentar: () => void }) {
  const scopedHref = useScopedHref();
  const { data, error, isPending, refetch } = useCierres({ desde: fecha, hasta: fecha, limite: FILAS }, true);
  if (error && !data) {
    return (
      <PanelError
        variant="inline"
        title="No se pudieron cargar"
        error={error}
        onRetry={() => {
          onReintentar();
          void refetch();
        }}
      />
    );
  }
  return (
    <ul className="text-tf-body mt-3" aria-busy={isPending}>
      {data
        ? data.items.map((item) => (
            <li key={item.id_externo}>
              <Link href={scopedHref(`/detalle?lic=${encodeURIComponent(item.id_externo)}`)} className={FILA_MAYOR}>
                <span className="truncate">
                  <TituloLicitacion titulo={item.titulo} unaLinea="siempre" />
                </span>{" "}
                <span className="flex items-baseline gap-3">
                  <span className="text-muted-foreground min-w-0 flex-1 truncate">
                    {item.organo_contratacion ? nombreCortoOrgano(item.organo_contratacion) : SIN_ORGANO}
                  </span>{" "}
                  <span className="tf-tnum flex-none font-semibold">
                    {/* Un cero es que la fuente no lo dio. */}
                    {item.importe ? formatCompactCurrency(item.importe) : EMPTY}
                  </span>
                </span>
              </Link>
            </li>
          ))
        : Array.from({ length: Math.min(cierran, FILAS) }, (_, i) => (
            <li key={i} className={FILA_MAYOR}>
              <Skeleton className="h-4 w-full rounded-sm" />
            </li>
          ))}
    </ul>
  );
}

/** Lo que cierra un día elegido en el mapa, o los días seguidos con más cierres. */
export function FichaCierres({
  tramo: { desde, hasta, count, de, a },
  dias,
  tuyas,
  enPlazo,
  onIr,
}: {
  /** Un día es un tramo que empieza y acaba en él. */
  tramo: Tramo;
  /** Los días con cierres, en orden. */
  dias: readonly DiaDeCierres[];
  /** Cuántas de ellas son tuyas. */
  tuyas: number;
  enPlazo: number;
  onIr: (dia: number) => void;
}) {
  const scopedHref = useScopedHref();
  const titulo = useRef<HTMLHeadingElement>(null);
  // Lo que se pulsa dentro de la ficha desaparece al cambiarla: el foco va a su título.
  const alTitulo = () => titulo.current?.focus({ preventScroll: true });
  const unDia = de === a;
  return (
    <>
      <p className="text-tf-body flex min-h-6 items-center font-semibold">
        {unDia
          ? mayuscula(formatDia(desde, { weekday: "long", day: "numeric", month: "long" }))
          : `Del ${tramoEnPalabras(desde, hasta)}`}
      </p>
      <h2 ref={titulo} tabIndex={-1} className="font-display text-tf-display mt-2 font-semibold outline-none">
        {cuantas(count)}
      </h2>
      <p className="text-tf-body text-muted-foreground mt-0.5">
        {!unDia ? `De las ${formatNumber(enPlazo)} en plazo` : de === 0 ? "Hoy" : de === 1 ? "Mañana" : `En ${de} días`}
        {tuyas > 0 && (tuyas === 1 ? ", 1 es tuya" : `, ${tuyas} son tuyas`)}
        {unDia && count > FILAS && ". Las mayores:"}
      </p>
      {!unDia && (
        <ul className="text-tf-body mt-3">
          {dias
            .filter((d) => d.dia >= de && d.dia <= a)
            .map((d) => (
              <li key={d.dia}>
                <button
                  type="button"
                  onClick={() => {
                    onIr(d.dia);
                    alTitulo();
                  }}
                  className={cn(FILA, "cursor-pointer")}
                >
                  <span className="flex-1">{mayuscula(formatDia(d.fecha, { weekday: "long", day: "numeric" }))}</span>{" "}
                  <span className="tf-tnum font-semibold">{formatNumber(d.count)}</span>
                </button>
              </li>
            ))}
        </ul>
      )}
      {unDia && count > 0 && <Mayores fecha={desde} cierran={count} onReintentar={alTitulo} />}
      {count > 0 && (
        <EnlaceFicha href={scopedHref(`/detalle?solo_abiertas=true&cierre_desde=${desde}&cierre_hasta=${hasta}`)}>
          {count === 1 ? "Verla en Licitaciones" : `Ver las ${formatNumber(count)} en Licitaciones`}
        </EnlaceFicha>
      )}
    </>
  );
}
