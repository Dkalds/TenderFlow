/**
 * La cabecera de Resultado: la conclusión en una frase y, debajo, de qué
 * periodo habla.
 *
 * Las cifras son las de sus tarjetas, dichas en corto: aquí no se suma ni se
 * divide nada (ADR-014). Sin ninguna, el titular se queda en la pregunta de la
 * vista.
 */
import type { ReactNode } from "react";

import type { Schemas } from "@/lib/api-types";
import { formatCompactCurrency, formatDate, formatNumber } from "@/lib/utils";

type Cuadro = Schemas["CuadroDireccion"];

/** «Cierres desde el 9 oct 2025 · frente al mismo periodo de hace un año». */
function Ventana({ cuadro }: { cuadro: Cuadro }) {
  if (!cuadro.periodo_desde) {
    return <>Cierres de todo el histórico, sin periodo con el que comparar</>;
  }
  const desde = formatDate(cuadro.periodo_desde);
  const hasta = cuadro.periodo_hasta ? formatDate(cuadro.periodo_hasta) : "hoy";
  return (
    <>
      Cierres del {desde} a {hasta}
      {cuadro.anterior_desde ? " · frente al mismo periodo de hace un año" : null}
    </>
  );
}

function Titular({ cuadro }: { cuadro: Cuadro }) {
  const tarjeta = (clave: string) => cuadro.tarjetas?.find((t) => t.clave === clave);
  const ganado = tarjeta("importe_adjudicado")?.valor;
  const ponderado = tarjeta("valor_ponderado");
  const cifra = (valor: number) => <span className="tf-tnum">{formatCompactCurrency(valor)}</span>;
  // Con su base siempre: las abiertas sin importe no están en la cifra.
  const n = ponderado?.n ?? 0;
  const base = `${formatNumber(n)} ${n === 1 ? "oportunidad abierta" : "oportunidades abiertas"} con importe`;
  if (ganado && ponderado?.valor != null) {
    return (
      <>
        <span className="text-primary">{cifra(ganado)}</span> ganados y {cifra(ponderado.valor)} ponderados en {base}
      </>
    );
  }
  if (ganado) return <>{cifra(ganado)} ganados</>;
  if (ponderado?.valor != null) {
    return (
      <>
        <span className="text-primary">{cifra(ponderado.valor)}</span> ponderados en {base}
      </>
    );
  }
  return <>Qué se ha ganado y qué viene</>;
}

/** `mandos` es la fila de controles; `children`, lo que sigue a la ventana en el subtítulo. */
export function TitularDireccion({
  cuadro,
  children,
  mandos,
}: {
  cuadro: Cuadro;
  children: ReactNode;
  mandos: ReactNode;
}) {
  return (
    <div className="space-y-4">
      <div>
        <h2 className="font-display text-tf-title md:text-tf-display max-w-6xl font-semibold text-balance">
          <Titular cuadro={cuadro} />
        </h2>
        <p className="text-tf-body text-muted-foreground mt-1.5 max-w-[80ch]">
          <Ventana cuadro={cuadro} />
          {children}
        </p>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">{mandos}</div>
    </div>
  );
}
