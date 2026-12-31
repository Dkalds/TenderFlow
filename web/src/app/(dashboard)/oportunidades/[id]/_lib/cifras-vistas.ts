/**
 * La cifra que acompaña a cada pestaña: cómo está esa parte sin abrirla.
 *
 * Son los recuentos de la API tal cual. Lo que no ha llegado o no consta se
 * queda en blanco: un cero diría que ya se sabe.
 */
import { duracionLegible } from "@/components/ficha/ficha-fechas";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { faltaPresentar, type Pursuit, type PursuitStatus } from "@/hooks/use-pursuits";
import { formatCompactCurrency } from "@/lib/utils";
import type { Vista } from "./vistas";

export interface CifraVista {
  /** Lo que se ve. */
  corta: string;
  /** Lo que se oye: «7/9» a secas no dice de qué. */
  larga: string;
  /** Queda algo por hacer ahí. */
  falta: boolean;
}

/** El nombre de la fase cabe en una pestaña de móvil. */
const FASE_CORTA: Partial<Record<PursuitStatus, string>> = {
  qualifying: "Cualificando",
  preparing: "Preparando",
};

export function cifrasDeVistas({
  pursuit,
  contraste,
  kit,
  licitacion,
}: {
  pursuit: Pick<Pursuit, "status" | "decision" | "offer_price_eur">;
  contraste?: { cumple: number; requisitos_extraidos: number };
  kit?: { listos: number; total: number };
  licitacion?: { duracion_valor?: number | null; duracion_unidad?: string | null };
}): Record<Vista, CifraVista | null> {
  const abierta = faltaPresentar(pursuit.status);
  const fase = FASE_CORTA[pursuit.status] ?? statusLabel(pursuit.status);
  const duracion = duracionLegible(licitacion?.duracion_valor, licitacion?.duracion_unidad);
  const oferta = pursuit.offer_price_eur;
  return {
    resumen: {
      corta: fase,
      larga: statusLabel(pursuit.status),
      falta: pursuit.status === "go_no_go" && pursuit.decision === "pending",
    },
    encaje: contraste?.requisitos_extraidos
      ? {
          corta: `${contraste.cumple}/${contraste.requisitos_extraidos}`,
          larga: `cumple ${contraste.cumple} de ${contraste.requisitos_extraidos} requisitos`,
          falta: abierta && contraste.cumple < contraste.requisitos_extraidos,
        }
      : null,
    precio:
      oferta != null
        ? {
            corta: formatCompactCurrency(oferta),
            larga: `oferta prevista de ${formatCompactCurrency(oferta)}`,
            falta: false,
          }
        : abierta
          ? { corta: "Sin oferta", larga: "sin oferta prevista", falta: pursuit.status === "preparing" }
          : null,
    oferta: kit?.total
      ? {
          corta: `${kit.listos}/${kit.total}`,
          larga: `${kit.listos} de ${kit.total} documentos listos`,
          falta: pursuit.status === "preparing" && kit.listos < kit.total,
        }
      : null,
    expediente: duracion ? { corta: duracion, larga: `dura ${duracion}`, falta: false } : null,
  };
}
