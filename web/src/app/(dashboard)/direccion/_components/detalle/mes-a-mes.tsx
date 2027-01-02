/** Si el previsto acierta: lo que decía cada mes, con una raya donde acabó el año. */
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import { dinero, ganadasSinImporte, mayuscula } from "../../_lib/cumbre";
import { mesSiguiente, previstosPorAnio, type PrevistosDelAnio } from "../../_lib/previstos";
import { Muestra } from "./capa";

function Anio({ anio, cerrado, cifra, sinImporte, meses, frase }: PrevistosDelAnio) {
  const mayor = Math.max(cifra, ...meses.map(({ valor }) => valor), 1);
  const pct = (valor: number) => `${(valor / mayor) * 100}%`;
  const raya = cerrado ? "bg-primary" : "bg-foreground";
  return (
    <section aria-labelledby={`previstos-${anio}`} className="min-w-0">
      <h3 id={`previstos-${anio}`} className="font-display text-tf-title font-semibold text-balance">
        {frase}
      </h3>
      {sinImporte > 0 ? (
        <p className="text-tf-body text-muted-foreground mt-1">{ganadasSinImporte(sinImporte)}</p>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
        <Muestra className="bg-foreground/12 h-4 w-5.5 rounded-sm">Lo que decías cada mes</Muestra>
        <Muestra className={cn("h-4 w-1", raya)}>{cerrado ? "Lo que ganaste" : "Lo que cuentas hoy"}</Muestra>
      </div>
      <ul className="text-tf-body mt-3" aria-label={`Previsto de cada mes de ${anio}`}>
        {meses.map(({ mes, valor }) => (
          <li key={mes} className="grid grid-cols-[5.5rem_minmax(0,1fr)_5.5rem] items-stretch gap-x-3">
            <span className="py-1.5">{mayuscula(mes)}</span>
            <span aria-hidden="true" className="relative">
              <span
                className="bg-foreground/12 absolute inset-y-1.5 left-0 rounded-r-sm"
                ref={medidas({ width: pct(valor) })}
              />
              {/* De fila en fila, una sola raya. */}
              <span
                className={cn("absolute inset-y-0 w-1 -translate-x-full", raya)}
                ref={medidas({ left: pct(cifra) })}
              />
            </span>
            <strong className="tf-tnum py-1.5 text-right font-semibold whitespace-nowrap">{dinero(valor)}</strong>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function MesAMes({ cuadro }: { cuadro: Schemas["CuadroDireccion"] }) {
  const anios = previstosPorAnio(cuadro);
  if (!anios || !cuadro.cumbre) return null;
  if (anios.length === 0) {
    return (
      <p className="text-tf-body mt-9">
        A partir de {mesSiguiente(cuadro.cumbre.hoy)} verás aquí lo que decías cada mes y en qué quedó.
      </p>
    );
  }
  return (
    <div className={cn("mt-9 grid gap-x-14 gap-y-9", anios.length > 1 ? "xl:grid-cols-2" : "max-w-3xl")}>
      {anios.map((uno) => (
        <Anio key={uno.anio} {...uno} />
      ))}
    </div>
  );
}
