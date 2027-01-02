"use client";

/**
 * La cabecera de Resultado: cuánto se ha ganado este año, cómo va frente al
 * objetivo y qué falta por saber.
 *
 * Es de un año natural y no del periodo elegido: un objetivo anual contado sobre
 * «90 días» no se podría leer. El año es este o, con `cerrado`, el pasado: entero,
 * sin nada por decidir. Las cifras vienen del backend
 * (`services/direccion_cumbre.py` y `direccion_prevision.py`).
 */
import * as React from "react";
import { ArrowDown } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useValoresAnimados } from "@/hooks/use-valores-animados";
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import {
  ANCHO_CERRADO,
  desdeCuando,
  dinero,
  fraseDelAnio,
  fraseDelAnioCerrado,
  levantarMontana,
  siGanas,
  type Cumbre,
  type Montana,
  type Oferta,
} from "../../_lib/cumbre";
import { BotonObjetivo } from "./boton-objetivo";
import { MontanaDelAnio } from "./montana";
import { BloquesOfertas, OfertasPendientes } from "./ofertas-pendientes";

/** El bloque de pino de borde a borde: el cuerpo del espacio lleva relleno y este lo deshace. */
export const MARCO_CUMBRE =
  "dark bg-rail text-foreground -mx-4 -mt-4 [--e:0.667] [--hoy:70%] [--ring:var(--sol)] md:-mx-6 md:-mt-5 lg:[--e:1] lg:[--hoy:76%]";
/** El sitio de la cifra: encima de la montaña en móvil y a su izquierda, sobre ella, en escritorio. */
export const SITIO_CIFRA = "relative z-20 px-4 pt-5 pb-2 lg:absolute lg:top-6 lg:left-6 lg:p-0";

function CifraCumbre({ children }: { children: string }) {
  return (
    <span
      className="cifra-cumbre font-display tf-tnum -ml-1 block font-semibold whitespace-nowrap"
      ref={medidas({ "--largo": String(children.length) })}
    >
      {children}
    </span>
  );
}

export function CumbreDireccion({
  cumbre,
  objetivo,
  organizationId,
  pendientes,
  sinBase = false,
  cerrado = false,
  otroAnio,
  onApuntar,
}: {
  cumbre: Cumbre;
  objetivo: Schemas["ObjetivoAnual"];
  organizationId: number;
  /** Las presentadas sin resultado, de la más antigua a la más reciente. */
  pendientes: { total: number; desde?: string | null };
  /** Con menos de cinco cierres no se dice en qué acabaría el año. */
  sinBase?: boolean;
  /** Un año que ya acabó: ni ofertas por decidir ni hoy. Su objetivo se corrige sin tocar el vigente. */
  cerrado?: boolean;
  /** El otro año que se puede ver desde aquí. */
  otroAnio?: { texto: string; onVer: () => void } | null;
  /** Abre la lista de las que esperan resultado. Sin ella, ya está a la vista. */
  onApuntar?: () => void;
}) {
  const meta = objetivo.objetivo_eur ?? null;
  const montana = React.useMemo(
    () => levantarMontana(cumbre, meta, cerrado ? ANCHO_CERRADO : undefined),
    [cumbre, meta, cerrado],
  );
  const [elegidas, setElegidas] = React.useState<ReadonlySet<number>>(new Set());
  const marcadas = montana.ofertas.filter((oferta) => elegidas.has(oferta.pursuit_id));
  const { falta } = siGanas(objetivo.ganado_eur, meta, marcadas);
  const sinImporte = objetivo.ganadas_sin_importe;

  const alternar = (oferta: Oferta) =>
    setElegidas((previas) => {
      const siguientes = new Set(previas);
      if (!siguientes.delete(oferta.pursuit_id)) siguientes.add(oferta.pursuit_id);
      return siguientes;
    });

  return (
    <section
      aria-label={`Lo ganado en ${objetivo.anio}`}
      className={cn(MARCO_CUMBRE, cerrado && "[--hoy:100%] lg:[--hoy:100%]")}
    >
      <div className="relative lg:h-[560px]">
        <div className={cn(SITIO_CIFRA, "lg:pointer-events-none lg:w-[min(34rem,48%)]")}>
          <h2>
            <CifraCumbre>{dinero(objetivo.ganado_eur)}</CifraCumbre>{" "}
            <span className="font-display text-tf-title lg:text-tf-display mt-3 block font-medium text-balance">
              {cerrado ? fraseDelAnioCerrado(objetivo, cumbre) : fraseDelAnio(objetivo, cumbre, sinBase)}
            </span>
          </h2>
          {cumbre.por_presentar_eur && !sinBase ? (
            <p className="text-tf-lede mt-2 text-pretty">
              Si ganas como siempre, te quedas en {dinero(cumbre.fin_historico_eur ?? 0)}: para llegar tienes que
              presentar otros {dinero(cumbre.por_presentar_eur)} que se decidan en {objetivo.anio}.
            </p>
          ) : null}
          {sinImporte > 0 ? (
            <p className="text-tf-body text-muted-foreground mt-2">
              {formatNumber(sinImporte)} {sinImporte === 1 ? "ganada no tiene" : "ganadas no tienen"} importe y no{" "}
              {sinImporte === 1 ? "suma" : "suman"}.
            </p>
          ) : null}
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 lg:pointer-events-auto lg:w-fit">
            {!cerrado && onApuntar && pendientes.total > 0 ? (
              <button
                type="button"
                onClick={onApuntar}
                className="tf-pressable bg-sol text-sol-foreground text-tf-body flex min-h-11 items-center gap-2 rounded-md pr-4 pl-3 text-left font-semibold hover:brightness-105 max-lg:w-full"
              >
                <span className="bg-sol-foreground text-sol grid h-6 min-w-6 flex-none place-items-center rounded-full px-1.5">
                  {formatNumber(pendientes.total)}
                </span>
                <span className="flex-1">
                  {pendientes.total === 1 ? "oferta" : "ofertas"} sin resultado
                  {desdeCuando(pendientes.desde, objetivo.anio)}: apúntalo
                </span>
                <ArrowDown aria-hidden="true" className="size-4 flex-none" />
              </button>
            ) : null}
            <BotonObjetivo
              organizationId={organizationId}
              anio={objetivo.anio}
              actual={meta}
              cerrado={cerrado}
              texto={cerrado ? (meta ? "Corregir el objetivo" : `Poner el objetivo de ${objetivo.anio}`) : undefined}
            />
            {otroAnio ? (
              <Button
                type="button"
                variant="link"
                className="text-foreground h-11 px-1 underline"
                onClick={otroAnio.onVer}
              >
                {otroAnio.texto}
              </Button>
            ) : null}
          </div>
        </div>
        {/* Otro año es otra montaña: se cambia de golpe. */}
        <Creciendo key={`${organizationId}-${objetivo.anio}`} montana={montana}>
          {(pintada, creciendo) => (
            <>
              <MontanaDelAnio montana={pintada} hoy={cumbre.hoy} cerrado={cerrado} objetivo={meta} llega={falta === 0}>
                <BloquesOfertas montana={pintada} creciendo={creciendo} elegidas={elegidas} />
              </MontanaDelAnio>
              {cerrado ? null : (
                <OfertasPendientes
                  montana={pintada}
                  creciendo={creciendo}
                  elegidas={elegidas}
                  ganado={objetivo.ganado_eur}
                  objetivo={meta}
                  anio={objetivo.anio}
                  despues={cumbre.presentadas_despues}
                  sinImporte={cumbre.presentadas_sin_importe}
                  onAlternar={alternar}
                />
              )}
            </>
          )}
        </Creciendo>
      </div>
    </section>
  );
}

/** Al ganar un contrato o cambiar el objetivo, la montaña sube hasta su medida nueva. */
function Creciendo({
  montana,
  children,
}: {
  montana: Montana;
  children: (pintada: Montana, creciendo: boolean) => React.ReactNode;
}): React.ReactNode {
  const [altoGanado, altoObjetivo, escala] = useValoresAnimados([
    montana.altoGanado,
    montana.altoObjetivo ?? 0,
    montana.escala,
  ]);
  return children(
    {
      ...montana,
      estratos: montana.estratos.map((estrato) => {
        const suelo = (estrato.suelo / montana.escala) * escala;
        // El recién ganado asoma por la cima a la vez que la montaña sube.
        const alto = Math.min((estrato.alto / montana.escala) * escala, Math.max(0, altoGanado - suelo));
        return { ...estrato, suelo, alto };
      }),
      altoGanado,
      altoObjetivo: montana.altoObjetivo && altoObjetivo,
      escala,
    },
    altoGanado !== montana.altoGanado || escala !== montana.escala,
  );
}
