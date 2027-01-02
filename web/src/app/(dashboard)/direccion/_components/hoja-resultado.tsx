/**
 * Bajo la montaña, tres respuestas del periodo elegido: cuánto ganas, dónde y
 * por qué se te escapan. Cada una es una frase con su dibujo; el margen de error,
 * los otros cortes y las cuentas de la preventa están en Detalle.
 *
 * Ninguna tasa se dice con menos de `n_minimo` cierres: el backend no la manda.
 */
import type { ReactNode } from "react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import type { Schemas } from "@/lib/api-types";
import type { PeriodoClave } from "@/lib/periodo";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import { CAPAS, enElPeriodo, enlaceDetalle } from "../_lib/capas";
import {
  filasPrincipales,
  fraseCorte,
  frasePerdidas,
  fraseTasa,
  motivoCorto,
  nombreFila,
  type FilaCorte,
} from "../_lib/hoja";
import { Puntos } from "./puntos";

type Cuadro = Schemas["CuadroDireccion"];

/** Por encima, un punto por oferta ya no se cuenta de un vistazo. */
const PUNTOS_TASA = 50;
const PUNTOS_FILA = 12;
const FILAS = 4;
const MOTIVOS = 5;
/** Las preguntas de Detalle que no tienen su resumen aquí. */
const EN_DETALLE = CAPAS.filter(({ clave }) => clave === "previsto" || clave === "radar" || clave === "coste");

export function Bloque({ id, titulo, children }: { id: string; titulo: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="min-w-0">
      <h2 id={id} className="font-display text-tf-title md:text-tf-display text-balance">
        {titulo}
      </h2>
      {children}
    </section>
  );
}

function CuantoGanas({ cuadro, tasa, periodo }: { cuadro: Cuadro; tasa: number; periodo: PeriodoClave }) {
  const { ganadas, cierres } = cuadro;
  const caben = cierres <= PUNTOS_TASA;
  return (
    <Bloque id="direccion-tasa" titulo={fraseTasa(tasa)}>
      <Puntos
        className="mt-5 max-w-72 gap-2"
        llenos={caben ? ganadas : Math.round(tasa * 10)}
        total={caben ? cierres : 10}
        columnas={10}
        etiqueta={`${formatNumber(ganadas)} ofertas ganadas de ${formatNumber(cierres)} cerradas`}
      />
      <p className="text-tf-body text-muted-foreground tf-tnum mt-3">
        {formatNumber(ganadas)} de {formatNumber(cierres)} cerradas {enElPeriodo(periodo)}.
        {cuadro.cierres_anterior
          ? ` ${periodo === "anio_pasado" ? "El año anterior" : "Hace un año"}, ${formatNumber(cuadro.ganadas_anterior ?? 0)} de ${formatNumber(cuadro.cierres_anterior)}.`
          : null}
      </p>
    </Bloque>
  );
}

/** Un punto por oferta o, si son muchas, una barra del mismo largo relativo. */
function Marcador({ fila, mayor }: { fila: FilaCorte; mayor: number }) {
  if (mayor <= PUNTOS_FILA) {
    return <Puntos llenos={fila.ganadas} total={fila.n} columnas={mayor} className="gap-1 [--punto:1rem]" />;
  }
  return (
    <svg className="h-3.5 w-full" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true">
      <rect className="fill-secondary" width={(fila.n / mayor) * 100} height="10" />
      <rect className="fill-primary" width={(fila.ganadas / mayor) * 100} height="10" />
    </svg>
  );
}

const FILA = "hover:bg-accent -mx-2 grid min-h-11 items-center gap-3 rounded-md px-2 md:min-h-9";

function DondeGanas({ corte, periodo }: { corte: Schemas["CorteDireccion"]; periodo: PeriodoClave }) {
  const filas = filasPrincipales(corte, FILAS);
  const mayor = Math.max(...filas.map((fila) => fila.n), 1);
  return (
    <Bloque id="direccion-donde" titulo={fraseCorte(corte) ?? "Así te va con cada tecnología"}>
      <ul className="mt-3">
        {filas.map((fila) => (
          <li key={fila.clave}>
            <Link
              href={enlaceDetalle("donde", periodo)}
              className={cn(FILA, "text-tf-body grid-cols-[6.5rem_minmax(0,1fr)_3.75rem]")}
            >
              <span className="truncate font-medium">{nombreFila(corte, fila)}</span>
              <Marcador fila={fila} mayor={mayor} />
              <span className="tf-tnum text-muted-foreground text-right">
                <strong className="text-foreground font-semibold">{formatNumber(fila.ganadas)}</strong> de{" "}
                {formatNumber(fila.n)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Bloque>
  );
}

function PorQueSeEscapan({ cuadro, periodo }: { cuadro: Cuadro; periodo: PeriodoClave }) {
  const motivos = [...(cuadro.perdidas_por_motivo ?? [])].sort((a, b) => b.n - a.n).slice(0, MOTIVOS);
  if (motivos.length === 0) {
    return (
      <Bloque
        id="direccion-perdidas"
        titulo={cuadro.perdidas === 0 ? "No has perdido ninguna" : "Aún no se sabe por qué se te escapan"}
      >
        {cuadro.perdidas > 0 ? (
          <p className="text-tf-body text-muted-foreground mt-3">
            Has perdido {formatNumber(cuadro.perdidas)}. Con {formatNumber(cuadro.perdidas_n_minimo)} verás el reparto
            por motivo.
          </p>
        ) : null}
      </Bloque>
    );
  }
  const mayor = motivos[0].n;
  return (
    <Bloque id="direccion-perdidas" titulo={frasePerdidas(motivos) ?? "Por qué se te escapan"}>
      <ul className="mt-3" aria-label="Pérdidas por motivo">
        {motivos.map((motivo, i) => (
          <li key={motivo.motivo}>
            <Link
              href={enlaceDetalle("perdidas", periodo)}
              className={cn(FILA, "text-tf-body grid-cols-[7.5rem_minmax(0,1fr)]")}
            >
              <span className={cn("truncate", i === 0 && "font-semibold")}>{motivoCorto(motivo.motivo)}</span>
              <span className="flex items-center gap-2">
                <span
                  className={cn("rounded-r-sm", i === 0 ? "bg-primary h-5.5" : "bg-muted-foreground/50 h-3.5")}
                  ref={medidas({ width: `${(motivo.n / mayor) * 82}%` })}
                />
                <strong className="tf-tnum font-semibold">{formatNumber(motivo.n)}</strong>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Bloque>
  );
}

/** Hay cierres de sobra en el histórico, pero no en el periodo elegido. */
function PocosEnElPeriodo({
  cuadro,
  periodo,
  onVerHistorico,
}: {
  cuadro: Cuadro;
  periodo: PeriodoClave;
  onVerHistorico: () => void;
}) {
  return (
    <Bloque
      id="direccion-tasa"
      titulo={`${cuadro.cierres === 1 ? "Solo hay 1 cierre" : `Solo hay ${formatNumber(cuadro.cierres)} cierres`} ${enElPeriodo(periodo)}`}
    >
      <p className="text-tf-body text-muted-foreground mt-2">
        Con menos de {formatNumber(cuadro.n_minimo)}, un porcentaje te engañaría.
      </p>
      <Button variant="outline" className="mt-4" onClick={onVerHistorico}>
        Ver el histórico ({formatNumber(cuadro.cierres_historico)} cierres)
      </Button>
    </Bloque>
  );
}

export function HojaResultado({
  cuadro,
  periodo,
  onVerHistorico,
}: {
  cuadro: Cuadro;
  periodo: PeriodoClave;
  onVerHistorico: () => void;
}) {
  const tasa = cuadro.tarjetas?.find((tarjeta) => tarjeta.clave === "tasa_exito")?.valor;
  const corte = cuadro.cortes?.find((candidato) => candidato.clave === "tecnologia");
  return (
    <>
      {cuadro.cierres < cuadro.n_minimo ? (
        <PocosEnElPeriodo cuadro={cuadro} periodo={periodo} onVerHistorico={onVerHistorico} />
      ) : (
        <div className="grid gap-x-14 gap-y-9 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.2fr)_minmax(0,1fr)]">
          {tasa != null ? <CuantoGanas cuadro={cuadro} tasa={tasa} periodo={periodo} /> : null}
          {corte ? <DondeGanas corte={corte} periodo={periodo} /> : null}
          <PorQueSeEscapan cuadro={cuadro} periodo={periodo} />
        </div>
      )}
      <nav
        aria-label="Más preguntas, en Detalle"
        className="border-divider text-tf-body text-muted-foreground flex flex-wrap items-center gap-x-7 border-t pt-3 max-md:flex-col max-md:items-start"
      >
        <span>Para mirar con calma, en Detalle:</span>
        {EN_DETALLE.map(({ clave, pregunta }) => (
          <Link
            key={clave}
            href={enlaceDetalle(clave, periodo)}
            className="text-primary flex min-h-11 items-center underline underline-offset-2 md:min-h-8"
          >
            {pregunta}
          </Link>
        ))}
      </nav>
    </>
  );
}
