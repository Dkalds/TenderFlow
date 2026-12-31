/**
 * ¿Dónde ganas? Un corte cada vez: el punto es la tasa y la banda, su margen de
 * error (Wilson, al 95 %). Solo lleva color la fila cuyo margen queda entero a
 * un lado de la media: con cinco cierres, veinte puntos pueden no ser nada.
 */
import Link from "next/link";

import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import { NOMBRE_CORTE } from "../../_lib/detalle";
import { enlaceDeCorte, formatoIntervalo, type Corte } from "../../_lib/formato";
import { nombreFila, type FilaCorte } from "../../_lib/hoja";
import { Muestra } from "./capa";

const POSICION = {
  por_encima: {
    texto: "Por encima de tu media",
    banda: "bg-primary",
    punto: "bg-primary-foreground",
    peso: "font-semibold",
  },
  por_debajo: { texto: "Por debajo de tu media", banda: "bg-warning", punto: "bg-estrato-1", peso: "font-semibold" },
  en_linea: { texto: "Aún no se distingue", banda: "bg-foreground/18", punto: "bg-foreground", peso: "" },
} as const;

const FILA = "grid grid-cols-[minmax(0,1fr)_auto] gap-x-5 md:grid-cols-[minmax(0,11rem)_minmax(0,1fr)_11rem]";

export function DondeLateral({
  cortes,
  activo,
  onElegir,
}: {
  cortes: readonly Corte[];
  activo: Corte["clave"] | undefined;
  onElegir: (clave: Corte["clave"]) => void;
}) {
  return (
    <div role="group" aria-label="Agrupar por" className="grid w-full grid-cols-2 gap-1 md:grid-cols-1">
      {cortes.map((corte) => (
        <button
          key={corte.clave}
          type="button"
          aria-pressed={corte.clave === activo}
          onClick={() => onElegir(corte.clave)}
          className={cn(
            "text-tf-body min-h-11 rounded-md px-4 text-left font-semibold transition-colors",
            corte.clave === activo ? "bg-foreground text-background" : "bg-foreground/10 hover:bg-foreground/15",
          )}
        >
          {NOMBRE_CORTE[corte.clave]}
        </button>
      ))}
    </div>
  );
}

function Fila({ corte, fila }: { corte: Corte; fila: FilaCorte }) {
  const nombre = nombreFila(corte, fila);
  const destino = enlaceDeCorte(corte.clave, fila.clave);
  const estilo = POSICION[fila.posicion ?? "en_linea"];
  const bajo = fila.intervalo_bajo ?? fila.valor ?? 0;
  const alto = fila.intervalo_alto ?? fila.valor ?? 0;
  return (
    <li className={cn(FILA, "items-center py-2 md:min-h-19 md:py-0")}>
      <span className="text-tf-body md:text-tf-lede min-w-0 font-semibold break-words max-md:order-1">
        {destino ? (
          <Link href={destino} className="hover:underline">
            {nombre}
          </Link>
        ) : (
          nombre
        )}
      </span>
      <span aria-hidden="true" className="relative col-span-2 block h-9 md:col-span-1 md:h-full">
        <span
          className={cn(
            "absolute top-1/2 h-7 -translate-y-1/2 rounded-full transition-[left,width] md:h-8.5",
            estilo.banda,
          )}
          ref={medidas({ left: `${bajo * 100}%`, width: `${(alto - bajo) * 100}%` })}
        />
        {corte.media != null ? (
          <span className="bg-foreground absolute inset-y-0 w-0.5" ref={medidas({ left: `${corte.media * 100}%` })} />
        ) : null}
        <span
          className={cn("absolute top-1/2 size-5 -translate-1/2 rounded-full transition-[left]", estilo.punto)}
          ref={medidas({ left: `${(fila.valor ?? 0) * 100}%` })}
        />
      </span>
      <span className="text-tf-body tf-tnum max-md:contents">
        <span className="font-display max-md:order-1 max-md:text-right">
          <strong className="text-tf-title md:text-tf-display font-semibold">{formatNumber(fila.ganadas)}</strong> de{" "}
          {formatNumber(fila.n)}
        </span>
        <span className={cn("max-md:order-1 max-md:col-span-2 md:block", estilo.peso)}>
          {estilo.texto}
          <span className="sr-only">: margen {formatoIntervalo(bajo, alto)}</span>
        </span>
      </span>
    </li>
  );
}

export function Donde({ corte, minimo }: { corte: Corte | undefined; minimo: number }) {
  const filas = corte?.filas ?? [];
  const sinBase = corte?.filas_sin_base ?? [];
  if (!corte || (filas.length === 0 && sinBase.length === 0)) {
    return <p className="text-tf-body">Se compara a partir de {formatNumber(minimo)} cierres por fila.</p>;
  }
  return (
    <>
      {filas.length > 0 ? (
        <>
          {corte.media != null ? (
            <p className={cn(FILA, "text-tf-meta font-semibold")}>
              <span className="relative col-span-2 block h-5 md:col-span-1 md:col-start-2">
                <span
                  className="absolute -translate-x-1/2 whitespace-nowrap"
                  // Que no se salga por los lados con una media muy baja o muy alta.
                  ref={medidas({ left: `clamp(5rem, ${corte.media * 100}%, calc(100% - 5rem))` })}
                >
                  Tu media, {Math.round(corte.media * 100)} %
                </span>
              </span>
            </p>
          ) : null}
          <ul aria-label={`Cuánto ganas por ${NOMBRE_CORTE[corte.clave].toLowerCase()}`}>
            {filas.map((fila) => (
              <Fila key={fila.clave} corte={corte} fila={fila} />
            ))}
          </ul>
          <div className="mt-4 flex flex-wrap gap-x-7 gap-y-1.5">
            <Muestra className="bg-foreground size-3.5 rounded-full">Lo que ganas</Muestra>
            <Muestra className="bg-foreground/25 h-3.5 w-8.5 rounded-full">
              Lo que puede moverse con tan pocos cierres
            </Muestra>
          </div>
        </>
      ) : null}
      {sinBase.length > 0 ? (
        <p className="text-tf-body tf-tnum mt-2 max-w-[80ch]">
          Con menos de {formatNumber(minimo)} cierres:{" "}
          {sinBase
            .map((fila) => `${nombreFila(corte, fila)}, ${formatNumber(fila.ganadas)} de ${formatNumber(fila.n)}`)
            .join("; ")}
          .
        </p>
      ) : null}
      {corte.filas_solapadas ? (
        <p className="text-tf-body mt-2">Un cierre puede contar en más de una fila: no suman el total.</p>
      ) : null}
    </>
  );
}
