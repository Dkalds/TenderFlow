"use client";

/** La respuesta a «qué vence»: el calendario en la banda y, en el papel, los meses y sus contratos. */

import { useMemo, useState } from "react";
import { cn, diaISO, formatCompactCurrency, formatMonth, formatNumber } from "@/lib/utils";
import { useCriba } from "../_hooks/use-criba";
import { useLimite } from "../_hooks/use-limite";
import { chipsDeFicha, type Ficha } from "../_lib/ficha";
import { contratos, titularListado, titularVencen } from "../_lib/frases";
import {
  enQueFechas,
  enVentana,
  mesesDe,
  mesesEntre,
  nombreMes,
  soloEseMes,
  tocaVentana,
  ultimoDia,
  type MesDibujado,
} from "../_lib/meses";
import { DibujoVencen, type PropsVencen } from "./dibujo-vencen";
import { Listas, useSalidasDeUnCero } from "./listado";
import { OtraLista } from "./otra-lista";
import { EnEstrecho, Titulo, useAncho, type PropsRespuesta } from "./respuesta-comun";
import { ATENUADO_SOLO, Banda, LADOS } from "./sobre-banda";

/** El mes con más importe de lo que se pide; `null` si solo entra en parte y no se sabe cuánto. */
function mesMasCargado(meses: readonly MesDibujado[], ficha: Ficha): MesDibujado | null {
  const suyos = meses.filter((m) => m.importe && tocaVentana(m.mes, ficha));
  if (suyos.length < 2) return null;
  const mayor = suyos.reduce((a, b) => (b.importe! > a.importe! ? b : a));
  return enVentana(`${mayor.mes}-01`, ficha) && enVentana(ultimoDia(mayor.mes), ficha) ? mayor : null;
}

/** Cuánto suman y qué mes pesa más. La API no da la suma si las fechas se salen de los meses. */
function cuantoSuma(suma: number, mayor: MesDibujado | null, hoy: string): string {
  const cargado =
    mayor &&
    `El mes más cargado es ${nombreMes(mayor.mes, hoy)}: ${formatCompactCurrency(mayor.importe)} en ${contratos(mayor.contratos)}.`;
  return [`Los que publican su importe suman ${formatCompactCurrency(suma)} adjudicados.`, cargado]
    .filter(Boolean)
    .join(" ");
}

export function Vencimientos(props: PropsRespuesta) {
  const { preguntas, respuesta, ficha, vigente, arriba, pie: _pie, ...marcado } = props;
  const { criba, actual } = useCriba(respuesta);
  const ancho = useAncho();
  const hoy = diaISO();
  const salidas = useSalidasDeUnCero(props, actual ? criba : null);
  const [mes, setMes] = useState<string | null>(null);

  const pedida = vigente.vence_hasta ?? null;
  const { valor: hasta, seMueve, mover, soltar } = useLimite(ficha.vence_hasta ?? null, pedida);
  const ventana = { vence_desde: ficha.vence_desde, vence_hasta: hasta };
  const meses = useMemo(() => (criba?.meses?.length ? mesesDe(criba.meses, ficha, hoy) : []), [criba, ficha, hoy]);
  const puntos = useMemo(() => criba?.puntos ?? [], [criba]);
  const enteros = actual && puntos.length === criba?.total_puntos;

  // Mientras se mueve el límite, lo que dice el dibujo, si están todos; si no, lo que respondió la API.
  // Sin la primera fecha, los que vencieron hace más no se dibujan.
  const seCuenta = seMueve && enteros && ficha.vence_desde != null;
  const dentro = seCuenta ? puntos.filter((p) => p.vence && enVentana(p.vence, ventana)) : [];
  const dudosos = seCuenta ? dentro.filter((p) => p.duda).length : respuesta.total_dudosos;
  const total = seCuenta ? dentro.length - dudosos : respuesta.total;
  const fechas = enQueFechas(seCuenta ? ventana : ficha, hoy);
  const titular = fechas
    ? titularVencen(total, dudosos, fechas)
    : titularListado({
        total,
        dudosos,
        condiciones: chipsDeFicha(ficha, (codigo) => codigo).length,
        conBaja: false,
        haySalida: salidas.length > 0,
      });
  const suma = actual && !seMueve ? criba?.importe_pedido : null;
  const texto = <Titulo titular={titular}>{suma ? cuantoSuma(suma, mesMasCargado(meses, ficha), hoy) : null}</Titulo>;
  const dibujo: PropsVencen | null =
    meses.length > 0 && puntos.length > 0
      ? {
          puntos,
          meses,
          ventana,
          hoy,
          deAntes: !actual,
          marcados: new Set(marcado.seleccion.map((s) => s.id)),
          onHasta: mover,
          onSoltarHasta: (nuevo) => {
            if (nuevo !== pedida) preguntas.corregir({ ...vigente, vence_hasta: nuevo });
            soltar();
          },
        }
      : null;
  const deEseMes = mes && meses.some((m) => m.mes === mes) ? mes : null;
  const ultimo = meses.at(-1)?.mes;
  const faltan = actual && [
    !enteros && dibujo && `Dibujados, los ${formatNumber(puntos.length)} de mayor importe.`,
    ultimo &&
      ficha.vence_hasta &&
      ficha.vence_hasta > ultimoDia(ultimo) &&
      `El calendario llega hasta ${nombreMes(ultimo, hoy)}; la lista sigue.`,
  ];
  const nota = faltan && faltan.filter(Boolean).join(" ");

  return (
    <>
      <Banda className={cn(dibujo && "pb-0")}>
        {dibujo && ancho ? (
          <DibujoVencen grande {...dibujo}>
            {texto}
          </DibujoVencen>
        ) : (
          <EnEstrecho texto={texto}>{dibujo && <DibujoVencen {...dibujo} />}</EnEstrecho>
        )}
      </Banda>
      {meses.length > 0 && (
        <Meses
          meses={meses}
          ventana={ventana}
          hoy={hoy}
          elegido={deEseMes}
          onElegir={setMes}
          entero={ancho}
          deAntes={!actual}
          nota={nota || null}
        />
      )}
      {deEseMes ? (
        <div className={cn(LADOS, "space-y-5 pt-5")}>
          {arriba}
          <OtraLista
            key={deEseMes}
            ficha={soloEseMes(ficha, deEseMes)}
            titulo={`${deEseMes < hoy.slice(0, 7) ? "Vencieron" : "Vencen"} en ${nombreMes(deEseMes, hoy)}`}
            {...marcado}
          />
        </div>
      ) : (
        <Listas {...props} salidas={salidas} />
      )}
    </>
  );
}

/** Los meses, debajo de su tramo del dibujo. Pulsar uno enseña solo sus contratos. */
function Meses({
  meses,
  ventana,
  hoy,
  elegido,
  onElegir,
  entero,
  deAntes,
  nota,
}: {
  meses: readonly MesDibujado[];
  ventana: PropsVencen["ventana"];
  hoy: string;
  elegido: string | null;
  onElegir: (mes: string | null) => void;
  /** Caben todos, cada uno bajo su tramo del dibujo. */
  entero: boolean;
  /** Son todavía los de la respuesta anterior. */
  deAntes: boolean;
  /** Lo que no cabe en el dibujo. */
  nota: string | null;
}) {
  // En estrecho hay que deslizar: los que ya pasaron, solo si se preguntó por ellos.
  const yaPasaron = ventana.vence_hasta != null && ventana.vence_hasta < hoy;
  const desde = ventana.vence_desde ?? (yaPasaron ? "" : hoy);
  const vistos = entero ? meses : meses.filter(({ mes }) => mes >= hoy.slice(0, 7) || mes >= desde.slice(0, 7));
  return (
    <div aria-busy={deAntes} className={cn(LADOS, ATENUADO_SOLO, "pt-2")}>
      <div
        role="group"
        aria-label="Contratos por mes"
        className="relative mx-auto flex max-w-[92rem] overflow-x-auto max-md:-mx-4 max-md:px-4"
      >
        {vistos.map(({ mes, contratos: n, importe }, i) => {
          const pide = tocaVentana(mes, ventana);
          const activo = mes === elegido;
          // El año, donde cambia.
          const conAnio = i === 0 || mes.endsWith("-01");
          return (
            <button
              key={mes}
              type="button"
              aria-pressed={activo}
              disabled={n === 0}
              onClick={() => onElegir(activo ? null : mes)}
              className={cn(
                "text-tf-micro focus-visible:ring-ring min-w-18 flex-1 cursor-pointer rounded-md px-0.5 py-1.5 text-center focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset disabled:cursor-default",
                activo
                  ? "bg-primary text-primary-foreground"
                  : pide
                    ? "bg-card text-foreground"
                    : "text-muted-foreground enabled:hover:bg-card",
              )}
            >
              <span className="block">{formatMonth(mes, conAnio)}</span>
              <strong className="font-display text-tf-lede tf-tnum block font-semibold">
                {/* Un mes que la respuesta anterior no traía no está vacío: aún no se sabe. */}
                {deAntes && n === 0 ? "—" : formatNumber(n)}
              </strong>
              <span className="block whitespace-nowrap">{importe ? formatCompactCurrency(importe) : "—"}</span>
              <span className="sr-only"> {mesesEntre(hoy, mes) < 0 ? "vencieron" : "vencen"}</span>
            </button>
          );
        })}
      </div>
      {nota && <p className="text-tf-meta text-muted-foreground mx-auto mt-1.5 max-w-[92rem]">{nota}</p>}
    </div>
  );
}
