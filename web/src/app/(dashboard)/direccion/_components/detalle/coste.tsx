/**
 * ¿Cuánto cuesta ofertar? El gasto en preparar lo que se cerró, partido según
 * cómo acabó. Lo que no tiene coste apuntado no suma, tampoco como cero.
 */
import { Button } from "@/components/ui/button";
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";

type Cuadro = Schemas["CuadroDireccion"];

export function CosteLateral({ sinCoste, onVer }: { sinCoste: number; onVer: () => void }) {
  if (sinCoste === 0) return null;
  return (
    <>
      <p className="text-tf-body">
        {sinCoste === 1 ? "A una oferta le falta" : `A ${formatNumber(sinCoste)} ofertas les falta`} el coste de
        prepararla. Apúntalo y verás si ganas dinero.
      </p>
      <Button size="lg" onClick={onVer}>
        {sinCoste === 1 ? "Completarla" : `Completar las ${formatNumber(sinCoste)}`}
      </Button>
    </>
  );
}

export function Coste({ cuadro }: { cuadro: Cuadro }) {
  const { gasto_preventa: gasto, preventa } = cuadro;
  const ciclo = cuadro.tarjetas?.find((tarjeta) => tarjeta.clave === "ciclo_dias")?.valor;
  const partes = [
    { nombre: "En las que ganaste", valor: gasto?.ganadas_eur ?? 0, tono: "bg-cumbre-cima text-rail" },
    { nombre: "En las que perdiste", valor: gasto?.perdidas_eur ?? 0, tono: "bg-rail" },
    { nombre: "Retiradas o desiertas", valor: gasto?.sin_adjudicar_eur ?? 0, tono: "bg-rail" },
  ].filter((parte) => parte.valor > 0);
  const horas = preventa?.horas_hasta_decision;
  const cifras = [
    horas != null && { valor: `${formatNumber(Math.round(horas))} h`, que: "en decidir si vas" },
    ciclo != null && { valor: `${formatNumber(Math.round(ciclo))} días`, que: "de encontrarla a saber el resultado" },
    gasto?.margen_eur != null && {
      valor: formatCurrency(gasto.margen_eur),
      que: `de margen en ${formatNumber(gasto.con_margen)} de las ${formatNumber(cuadro.ganadas)} ganadas`,
    },
    preventa?.horas != null && {
      valor: `${formatNumber(preventa.horas)} h`,
      que: `apuntadas en ${formatNumber(preventa.con_horas)} ofertas`,
    },
  ].filter((cifra) => cifra !== false);
  return (
    <div className="space-y-7">
      {partes.length > 0 ? (
        <dl className="flex gap-1 overflow-hidden rounded-md max-md:flex-col md:h-42">
          {partes.map(({ nombre, valor, tono }) => (
            <div
              key={nombre}
              className={cn("flex min-w-34 basis-0 flex-col justify-between gap-3 px-4 py-4 max-md:basis-auto", tono)}
              ref={medidas({ "flex-grow": String(valor) })}
            >
              <dt className="text-tf-body font-semibold">{nombre}</dt>
              <dd className="font-display tf-tnum text-tf-title lg:text-tf-hero font-semibold whitespace-nowrap">
                {formatCurrency(valor)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      {cifras.length > 0 ? (
        <dl className="flex flex-wrap gap-x-14 gap-y-5 max-md:flex-col">
          {cifras.map(({ valor, que }) => (
            <div key={que} className="flex flex-col-reverse">
              <dt className="text-tf-body">{que}</dt>
              <dd className="font-display tf-tnum text-tf-display font-semibold">{valor}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}
