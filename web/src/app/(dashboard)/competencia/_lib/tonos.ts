/** El color de cada país del mapa según la pregunta activa, y la leyenda que lo explica. */

import { formatNumber, formatPercent } from "@/lib/utils";

import type { Metrica } from "../_hooks/competidores-types";
import { CAMBIO, conBaja, type Empresa, type Modo, PRIMERAS } from "./preguntas";

/** Relleno del país, su tinta, y la muestra de la leyenda (las clases van escritas enteras para que Tailwind las vea). */
interface Tono {
  relleno: string;
  tinta: string;
  muestra: string;
}
const OSCURA = "fill-rail";
const CLARA = "fill-foreground";

const TONOS = {
  cima: { relleno: "fill-cumbre-media", tinta: OSCURA, muestra: "bg-cumbre-media" },
  alto: { relleno: "fill-territorio", tinta: OSCURA, muestra: "bg-territorio" },
  medio: { relleno: "fill-rio-1", tinta: CLARA, muestra: "bg-rio-1" },
  bajo: { relleno: "fill-rio-2", tinta: CLARA, muestra: "bg-rio-2" },
  llano: { relleno: "fill-rio-3", tinta: CLARA, muestra: "bg-rio-3" },
  apagado: { relleno: "fill-rio-5", tinta: "fill-rail-muted", muestra: "bg-rio-5" },
  cae: { relleno: "fill-territorio-cae", tinta: OSCURA, muestra: "bg-territorio-cae" },
} satisfies Record<string, Tono>;

/** Del más claro, el del mayor, al más oscuro. */
export function tonoPorTamano(valor: number, mayor: number): Tono {
  const parte = mayor > 0 ? valor / mayor : 0;
  if (parte >= 0.8) return TONOS.cima;
  if (parte >= 0.35) return TONOS.alto;
  if (parte >= 0.17) return TONOS.medio;
  return parte >= 0.1 ? TONOS.bajo : TONOS.llano;
}

/** El tono y la cifra de una empresa para la pregunta activa. La cifra vacía es «no hay qué decir». */
export function pinta(modo: Modo, empresa: Empresa, mayor: number, metrica: Metrica): Tono & { cifra: string } {
  switch (modo) {
    case "manda":
      return {
        ...tonoPorTamano(empresa.peso, mayor),
        cifra: metrica === "importe" ? formatPercent(empresa.parte) : formatNumber(empresa.count),
      };
    case "reparto":
      return empresa.puesto <= PRIMERAS
        ? { ...TONOS.cima, cifra: formatPercent(empresa.parte) }
        : { ...TONOS.apagado, cifra: "" };
    case "baja": {
      if (!conBaja(empresa)) return { ...TONOS.apagado, cifra: "" };
      const baja = empresa.baja_media;
      const tono = baja >= 20 ? TONOS.cima : baja >= 14 ? TONOS.alto : baja >= 10 ? TONOS.medio : TONOS.llano;
      return { ...tono, cifra: formatPercent(baja) };
    }
    case "mueve": {
      if (!empresa.anterior) return { ...TONOS.apagado, cifra: "" };
      const cambio = empresa.count - empresa.anterior.count;
      const tono = cambio >= CAMBIO ? TONOS.cima : cambio <= -CAMBIO ? TONOS.cae : TONOS.llano;
      return { ...tono, cifra: `${formatNumber(empresa.anterior.count)} → ${formatNumber(empresa.count)}` };
    }
  }
}

export function leyenda(modo: Modo, metrica: Metrica): { muestra: string; texto: string }[] {
  const de = (tono: Tono, texto: string) => ({ muestra: tono.muestra, texto });
  switch (modo) {
    case "manda":
      return [
        de(
          TONOS.cima,
          metrica === "importe"
            ? "Cuanta más cuota, más grande y más claro"
            : "Cuantos más contratos, más grande y más claro",
        ),
      ];
    case "reparto":
      return [de(TONOS.cima, "Las cinco primeras"), de(TONOS.apagado, "Las demás")];
    case "baja":
      return [
        de(TONOS.cima, "20% o más"),
        de(TONOS.alto, "14 a 20%"),
        de(TONOS.medio, "10 a 14%"),
        de(TONOS.llano, "Menos del 10%"),
        de(TONOS.apagado, "Pocos datos"),
      ];
    case "mueve":
      return [
        de(TONOS.cima, `Al menos ${CAMBIO} contratos más`),
        de(TONOS.llano, "Parecido"),
        de(TONOS.cae, `Al menos ${CAMBIO} menos`),
      ];
  }
}
