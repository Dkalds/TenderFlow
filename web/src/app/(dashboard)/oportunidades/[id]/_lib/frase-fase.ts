/**
 * La frase que abre la ficha: en qué punto está y, debajo, qué toca.
 *
 * Sale de la fase y de los recuentos que ya da la API (el contraste del pliego y
 * el kit). Lo que no ha llegado no se afirma: la segunda línea se queda en lo
 * que se sabe seguro.
 */
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { GO_NO_GO } from "../../_lib/en-juego";
import { pliegoLeido } from "./conclusion-requisitos";

export interface Frase {
  primera: string;
  segunda: string | null;
  /** Espera por alguien: la segunda línea va en amarillo. */
  espera: boolean;
}

export interface ContextoFrase {
  contraste?: {
    ficha_estado?: string | null;
    requisitos_extraidos: number;
    no_cumple: number;
    desconocido_extraidos: number;
  };
  kit?: { listos: number; total: number };
}

export function cuantos(n: number, una: string, varias: string): string {
  return `${n} ${n === 1 ? una : varias}`;
}

export function fraseDeFase(pursuit: Pursuit, { contraste, kit }: ContextoFrase, ahora: number = Date.now()): Frase {
  const frase = (primera: string, segunda: string | null, espera = false): Frase => ({ primera, segunda, espera });
  const motivo = pursuit.outcome_reason_code ? `${etiquetaMotivo(pursuit.outcome_reason_code)}.` : null;
  const vencida =
    faltaPresentar(pursuit.status) && plazoVisual(pursuit.tender_deadline, ahora)?.banda === "pasado"
      ? "El plazo ya pasó."
      : null;

  switch (pursuit.status) {
    case "identified":
      return frase(
        "Acaba de entrar.",
        vencida ?? (contraste && !pliegoLeido(contraste.ficha_estado) ? "Toca leer el pliego." : "Toca ver si encaja."),
        vencida != null,
      );
    case "qualifying": {
      // Solo las dudas quedan por cerrar, como en «Lo siguiente»: lo que no se cumple ya se sabe.
      const dudas = contraste?.desconocido_extraidos ?? 0;
      const toca = !contraste
        ? "Toca ver qué pide el pliego."
        : contraste.requisitos_extraidos === 0
          ? pliegoLeido(contraste.ficha_estado)
            ? "El pliego no trae requisitos que contrastar."
            : "Falta leer el pliego."
          : dudas > 0
            ? `${dudas === 1 ? "Falta" : "Faltan"} ${cuantos(dudas, "requisito", "requisitos")} por cerrar.`
            : contraste.no_cumple > 0
              ? `No cumples ${cuantos(contraste.no_cumple, "requisito", "requisitos")}. Toca decidir.`
              : "Ya se puede decidir.";
      return frase("Midiendo si encaja.", vencida ?? toca, vencida != null);
    }
    case "go_no_go":
      if (pursuit.decision === "pending") return frase("Espera", `tu ${GO_NO_GO}.`, true);
      return pursuit.decision === "go"
        ? frase("A por ella.", vencida ?? "Falta empezar la oferta.", true)
        : frase("Se decidió que no.", "Falta retirarla.", true);
    case "preparing": {
      const faltan = kit ? kit.total - kit.listos : null;
      const toca =
        faltan == null || kit!.total === 0
          ? "Toca preparar la oferta."
          : faltan > 0
            ? `${faltan === 1 ? "Falta" : "Faltan"} ${cuantos(faltan, "documento", "documentos")}.`
            : "Falta presentarla.";
      return frase("A por ella.", vencida ?? toca, true);
    }
    case "submitted":
      return pursuit.adjudicacion
        ? frase("Presentada.", "Ya hay adjudicación.", true)
        : frase("Presentada.", "Ahora decide el órgano.");
    case "won":
      return frase("Ganada.", "Ahora es un contrato.");
    case "lost":
      return frase("Perdida.", motivo ?? "Falta anotar por qué.", motivo == null);
    case "withdrawn":
      return frase("Retirada.", motivo);
  }
}
