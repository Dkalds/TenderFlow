"use client";

/** El contrato que pesa demasiado en una suma: decirlo, quitarlo y volver a contarlo. */

import { useRef } from "react";
import { flushSync } from "react-dom";
import { Button } from "@/components/ui/button";
import { deOrgano, nombreCortoOrgano } from "@/lib/organo";
import { formatCompactCurrency } from "@/lib/utils";
import type { Respuesta } from "../_hooks/use-preguntas";
import type { Punto } from "../_lib/criba";
import type { CIFRA } from "../_lib/ficha";
import { comparar, parteDe } from "../_lib/frases";
import type { Vaso } from "./dibujo-vasos";

export type Salida = keyof typeof CIFRA;
export type Cifra = NonNullable<Respuesta["cifras"]>[number];

const elOrgano = ({ organo }: Punto) => (organo ? `el ${deOrgano(nombreCortoOrgano(organo))}` : "el mayor");

interface Cuenta {
  /** Ya sin lo apartado. */
  cifras: readonly Cifra[];
  vasos: readonly Vaso[];
  apartados: ReadonlySet<string>;
}

/** El mayor del último año, si él solo pesa al menos la cuarta parte de lo que suma ese año. */
function elQueMasPesa({ cifras, vasos, apartados }: Cuenta): { punto: Punto; parte: string } | null {
  const ultimo = vasos.at(-1);
  const punto = ultimo?.puntos.find((p) => !apartados.has(p.id_externo));
  const suya = cifras.find((c) => String(c.anio) === ultimo?.clave);
  // Entre dos o tres, que uno pese la mitad no es noticia.
  if (!punto || !suya || suya.contratos < 4) return null;
  const parte = parteDe(punto.importe ?? 0, suya.valor ?? 0);
  return parte ? { punto, parte } : null;
}

/** Los apartados, cada uno una vez aunque ponga algo en varios años. */
function losApartados({ vasos, apartados }: Cuenta): Punto[] {
  const porId = new Map<string, Punto>();
  for (const p of vasos.flatMap((v) => v.puntos)) {
    if (!apartados.has(p.id_externo)) continue;
    porId.set(p.id_externo, { ...p, importe: (porId.get(p.id_externo)?.importe ?? 0) + (p.importe ?? 0) });
  }
  return [...porId.values()];
}

/**
 * Cómo quedan los dos últimos años sin lo apartado. Un apartado puede poner algo en un año cuyos contratos no
 * llegan todos: como mucho, lo del menor de los que llegan. Si eso cambiaría la comparación, se dice eso en su lugar.
 */
function sinApartados({ cifras, vasos }: Cuenta, fuera: readonly Punto[]): string {
  const sin = fuera.length === 1 ? `Sin ${elOrgano(fuera[0])}` : "Sin los que has apartado";
  const [ahora, antes] = cifras.flatMap(({ anio, valor }) => {
    if (valor == null) return [];
    const vaso = vasos.find((v) => v.clave === String(anio));
    const recortado = vaso && vaso.puntos.length < vaso.total;
    const sinVer = fuera.filter((f) => !vaso?.puntos.some((p) => p.id_externo === f.id_externo)).length;
    const deMas = recortado ? sinVer * (vaso.puntos.at(-1)?.importe ?? 0) : 0;
    return [{ anio: Number(anio), valor, minimo: valor - deMas }];
  });
  if (!ahora || !antes) return `${sin}.`;
  const [una, otra] = [
    comparar([ahora.minimo, ahora.anio], [antes.valor, antes.anio]),
    comparar([ahora.valor, ahora.anio], [antes.minimo, antes.anio]),
  ];
  if (una && una === otra) return `${sin}, ${una}`;
  const aMedias = [antes, ahora].filter((c) => c.minimo < c.valor).map((c) => c.anio);
  return aMedias.length > 0 ? `${sin}. En ${aMedias.join(" y ")} solo se quita lo que se dibuja.` : `${sin}.`;
}

export function LoQuePesa({ salida, ...cuenta }: Cuenta & { salida: Salida }) {
  const { vasos } = cuenta;
  const fuera = losApartados(cuenta);
  if (fuera.length > 0) return <>{sinApartados(cuenta, fuera)}</>;
  const mayor = elQueMasPesa(cuenta);
  if (!mayor) return null;
  const hecho = salida === "suma_presupuesto" ? "licitado" : "adjudicado";
  const ultimo = vasos.at(-1)?.nombre;
  return (
    <>
      Un solo contrato, {elOrgano(mayor.punto)}, suma {formatCompactCurrency(mayor.punto.importe)}: {mayor.parte} de lo{" "}
      {hecho}
      {ultimo && ` en ${ultimo}`}.
    </>
  );
}

const BOTON = "h-auto min-h-9 max-w-full py-1.5 whitespace-normal max-md:min-h-11";

/** Quitar de la suma el que más pesa, y volver a contar los que se quitaron. */
export function Apartar({ onAlternar, ...cuenta }: Cuenta & { onAlternar: (id: string) => void }) {
  const grupo = useRef<HTMLDivElement>(null);
  const mayor = elQueMasPesa(cuenta)?.punto;
  // Un contrato tiene un solo botón, apartado o no: al pulsarlo sigue siendo el mismo y conserva el foco.
  const botones = [
    ...(mayor ? [{ id: mayor.id_externo, texto: `Apartar ${elOrgano(mayor)}` }] : []),
    ...losApartados(cuenta).map((p) => ({
      id: p.id_externo,
      texto: `Volver a contar ${elOrgano(p)}, ${formatCompactCurrency(p.importe)}`,
    })),
  ];
  const alternar = (id: string) => {
    flushSync(() => onAlternar(id));
    // Uno que ya no pesa tanto se queda sin botón.
    if (!grupo.current?.contains(document.activeElement)) grupo.current?.focus({ preventScroll: true });
  };
  return (
    <div
      ref={grupo}
      role="group"
      aria-label="Apartar de la suma"
      tabIndex={-1}
      className="flex flex-wrap gap-2 not-empty:mt-3 focus:outline-none"
    >
      {botones.map(({ id, texto }) => (
        <Button key={id} type="button" variant="outline" className={BOTON} onClick={() => alternar(id)}>
          {texto}
        </Button>
      ))}
    </div>
  );
}
