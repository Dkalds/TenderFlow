/**
 * El cuadro de Dirección como CSV, para llevarlo a comité.
 *
 * Lleva **las cifras que ha mandado la API** para el periodo que se está viendo,
 * con su `n` y su margen: no recalcula nada (ADR-014). Una fila por cifra, para
 * que se pueda filtrar y pegar en una hoja. Los porcentajes van en puntos.
 */
import type { Schemas } from "@/lib/api-types";
import { csvBlob, descargarBlob } from "@/lib/export";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { etiquetaEtapa } from "@/lib/pipeline-ponderado";
import { diaISO } from "@/lib/utils";
import { comoAcabo } from "./detalle";

type Cuadro = Schemas["CuadroDireccion"];
type Celda = string | number | null | undefined;

const CABECERA = [
  "seccion",
  "concepto",
  "valor",
  "unidad",
  "n",
  "valor_hace_un_año",
  "n_hace_un_año",
  "margen_bajo",
  "margen_alto",
  "nota",
];

const UNIDAD = { eur: "€", dias: "días", pct: "%" } as const;

const puntos = (fraccion: number | null | undefined): number | null =>
  fraccion == null ? null : Math.round(fraccion * 1000) / 10;

/** Las filas del CSV, con la cabecera. */
export function filasDelCuadro(cuadro: Cuadro): Celda[][] {
  const filas: Celda[][] = [CABECERA];
  const fila = (
    seccion: string,
    concepto: string,
    valor: Celda,
    unidad: string,
    resto: { n?: number; antes?: Celda; nAntes?: Celda; bajo?: Celda; alto?: Celda; nota?: Celda } = {},
  ) =>
    filas.push([
      seccion,
      concepto,
      valor,
      unidad,
      resto.n,
      resto.antes,
      resto.nAntes,
      resto.bajo,
      resto.alto,
      resto.nota,
    ]);

  fila("Periodo", "Desde", cuadro.periodo_desde ? diaISO(new Date(cuadro.periodo_desde)) : "histórico", "fecha");
  // El límite no entra en el periodo: el último día es el de justo antes.
  const hasta = cuadro.periodo_hasta ? diaISO(Date.parse(cuadro.periodo_hasta) - 1, "UTC") : diaISO();
  fila("Periodo", "Hasta", hasta, "fecha");

  for (const tarjeta of cuadro.tarjetas ?? []) {
    const cifra = (valor: number | null | undefined) => (tarjeta.unidad === "pct" ? puntos(valor) : valor);
    fila("Cifras", tarjeta.etiqueta, cifra(tarjeta.valor), UNIDAD[tarjeta.unidad], {
      n: tarjeta.n,
      antes: cifra(tarjeta.anterior),
      nAntes: tarjeta.n_anterior,
      nota: tarjeta.nota,
    });
  }

  const p = cuadro.preventa;
  if (p) {
    const seccion = "Preventa · altas del periodo";
    fila(seccion, "Oportunidades", p.oportunidades, "oportunidades");
    fila(seccion, "Mediana hasta decisión", p.horas_hasta_decision, "h", { n: p.decisiones });
    fila(seccion, "Horas registradas", p.horas, "h", { n: p.con_horas });
    fila(seccion, "Coste registrado", p.coste_eur, "€", { n: p.con_coste });
    fila(seccion, "Ganadas", p.ganadas, "oportunidades");
    fila(seccion, "Margen de ejecución", p.margen_ejecucion_eur, "€", { n: p.con_margen });
    fila(seccion, "Saldo tras preventa", p.saldo_eur, "€");
  }
  fila("Ofertas abiertas", "Margen de ejecución, ponderado hoy", cuadro.margen_ponderado_eur, "€", {
    n: cuadro.con_margen_ponderado,
    nota: `De ${cuadro.ofertas_abiertas} abiertas, las que tienen costes`,
  });

  for (const objetivo of [cuadro.objetivo, cuadro.anio_anterior?.objetivo]) {
    if (!objetivo) continue;
    const seccion = `Objetivo de ${objetivo.anio}`;
    fila(seccion, "Objetivo", objetivo.objetivo_eur, "€");
    fila(seccion, "Ganado", objetivo.ganado_eur, "€");
    // Un año que ya acabó no tiene nada previsto.
    if (objetivo === cuadro.objetivo) {
      fila(seccion, "Previsto con el pipeline abierto, ponderado", objetivo.previsto_eur, "€");
    }
    fila(seccion, "Falta", objetivo.falta_eur, "€");
  }
  for (const { mes, fin_previsto_eur: previsto } of cuadro.previstos ?? []) {
    fila(`Previsto a fin de ${mes.slice(0, 4)}`, mes.slice(0, 7), previsto, "€");
  }

  for (const corte of cuadro.cortes ?? []) {
    for (const linea of [...(corte.filas ?? []), ...(corte.filas_sin_base ?? [])]) {
      fila(`Tasa de éxito por ${corte.titulo.toLowerCase()}`, linea.etiqueta ?? linea.clave, puntos(linea.valor), "%", {
        n: linea.n,
        bajo: puntos(linea.intervalo_bajo),
        alto: puntos(linea.intervalo_alto),
        nota: linea.valor == null ? `Sin base: menos de ${cuadro.n_minimo} cierres` : null,
      });
    }
  }

  for (const motivo of cuadro.perdidas_por_motivo ?? []) {
    fila("Pérdidas por motivo", etiquetaMotivo(motivo.motivo), puntos(motivo.pct), "%", { n: motivo.n });
  }
  for (const motivo of cuadro.retiradas_por_motivo ?? []) {
    fila("Retiradas por motivo", etiquetaMotivo(motivo.motivo), puntos(motivo.pct), "%", { n: motivo.n });
  }
  fila("Cierres", "Pérdidas", cuadro.perdidas, "oportunidades");
  fila("Cierres", "Desiertas o anuladas", cuadro.desiertas, "oportunidades");
  fila("Cierres", "Retiradas", cuadro.retiradas, "oportunidades");
  fila("Cierres", "Presentadas sin resultado, hoy", cuadro.pendientes_resultado, "oportunidades");

  for (const banda of cuadro.radar_quality?.bandas ?? []) {
    fila("Precisión del Radar", banda.banda, puntos(banda.precision), "%", {
      n: banda.resueltas,
      nota: banda.precision == null ? "Sin base" : null,
    });
  }
  for (const etapa of cuadro.probabilidades_etapa ?? []) {
    fila("Probabilidad por etapa", etiquetaEtapa(etapa.etapa), etapa.usada, "%", {
      n: etapa.n,
      nota: etapa.observada != null ? `Histórico: ${etapa.observada} %` : "Histórico sin base",
    });
  }
  for (const cierre of cuadro.retrospectiva ?? []) {
    const concepto = cierre.cliente ? `${cierre.cliente}: ${cierre.titulo}` : cierre.titulo;
    fila("Cierre a cierre · oferta", concepto, cierre.oferta_eur, "€", {
      nota: `${comoAcabo(cierre)}, ${cierre.cerrada ?? "sin fecha"}`,
    });
    if (cierre.preventa_eur != null) fila("Cierre a cierre · preventa", concepto, cierre.preventa_eur, "€");
    if (cierre.saldo_eur != null) fila("Cierre a cierre · saldo", concepto, cierre.saldo_eur, "€");
  }
  return filas;
}

export function exportarCuadro(cuadro: Cuadro): void {
  descargarBlob(`direccion_${diaISO()}.csv`, csvBlob(filasDelCuadro(cuadro)), "direccion");
}
