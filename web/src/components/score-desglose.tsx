"use client";

import { Badge } from "@/components/ui/badge";
import { filasDesglose } from "@/lib/desglose-score";
import { cn, formatNumber } from "@/lib/utils";
import { riesgoLabel } from "@/lib/riesgos";

/**
 * De qué está hecho el score, en la pantalla donde se decide.
 *
 * El Radar ordena la bandeja entera por este número, y el desglose ya viene en
 * el mismo payload que pinta la fila (`ScoredOpportunity.desglose`). En un
 * producto que vende confianza en el dato, un número que ordena y no se explica
 * no se lee como preciso: se lee como opaco.
 *
 * Este componente es la pieza compartida para que las dos superficies no
 * puedan divergir en las etiquetas ni en el orden de las dimensiones.
 */

/**
 * Contra qué se midió la afinidad (S2.4, `ScoringSignalsHealth.afinidad_origen`).
 *
 * La barra «Afinidad» dice cuánto encaja; esto dice **con qué**, que es lo que
 * cambia su significado. Desde S2.4 el portfolio puede salir de dos sitios: el
 * perfil personal de quien mira, o la capacidad declarada de su organización
 * (referencias y familias de `/equipo`). No es lo mismo «encaja con lo que tú
 * dijiste que haces» que «encaja con lo que ha hecho tu empresa», y quien lee
 * el desglose para decidir si puja merece saber cuál de las dos está viendo.
 *
 * `ninguno` no se calla ni se pinta como avería: es la explicación de por qué
 * la fila «Afinidad» puede no estar, y el camino para arreglarlo.
 */
const AFINIDAD_ORIGEN_TEXTO: Record<string, string> = {
  perfil: "Afinidad medida contra tu perfil personal.",
  organizacion: "Afinidad medida contra la capacidad declarada de tu organización.",
  ninguno: "Ni tu perfil ni tu organización declaran a qué se dedica tu equipo: la afinidad no mide encaje.",
};

const cifra = (n: number) => formatNumber(n, "es-ES", { decimales: 1 });

export interface ScoreDesgloseProps {
  desglose: Record<string, number> | undefined;
  /** Puntos máximos por dimensión (`ScoredOpportunity.pesos`): la barra mide contra ellos. */
  pesos?: Record<string, number>;
  /** Banderas de riesgo que acompañan al score, si las hay. */
  riesgos?: string[];
  /**
   * F1.3 — el mismo cálculo en castellano, generado en backend
   * (`ScoredOpportunity.explicacion`). Se pinta **debajo** de las barras: el
   * dibujo se lee de un vistazo y las frases lo razonan.
   *
   * No se deriva aquí ni se reescribe: el frontend no fabrica analítica
   * (ADR-014), y además así el texto es idéntico en la tarjeta, en el
   * inspector y en el PDF de F2.7.
   */
  explicacion?: string[];
  /**
   * S2.4 — `perfil | organizacion | ninguno`, tal cual lo emite
   * `ScoringSignalsHealth.afinidad_origen`. Es de la respuesta entera, no de
   * la fila: viaja en `signals`, no en `ScoredOpportunity`.
   *
   * Opcional a propósito: un valor desconocido (o ausente) no pinta nada en
   * vez de inventar una procedencia. El frontend no fabrica analítica
   * (ADR-014); aquí solo rotula lo que el backend ya declaró.
   */
  afinidadOrigen?: string | null;
}

export function ScoreDesglose({ desglose, pesos, riesgos, explicacion, afinidadOrigen }: ScoreDesgloseProps) {
  const filas = filasDesglose(desglose, pesos);
  const frases = explicacion ?? [];
  const origenTexto = afinidadOrigen ? AFINIDAD_ORIGEN_TEXTO[afinidadOrigen] : undefined;

  if (filas.length === 0 && frases.length === 0) {
    // "Sin desglose" y no una lista vacía: el hueco silencioso se lee como que
    // la pieza está rota, no como que este expediente no tiene detalle.
    return <p className="text-tf-meta text-muted-foreground">Este expediente no trae desglose de puntuación.</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      {filas.map(({ dimension, nombre, puntos, maximo, parte, nota }) => (
        <div key={dimension} className="grid grid-cols-[120px_1fr_auto] items-center gap-3">
          <span className="text-tf-body">{nombre}</span>
          {/* Sin transición: el popover se monta cada vez que se abre, y la
              barra tiene que estar ya en su valor. El riesgo no tiene máximo
              que llenar: resta, y va solo su cifra. */}
          {nota || (maximo == null && pesos) ? (
            <span />
          ) : (
            <svg
              role="progressbar"
              aria-valuenow={Math.max(0, Math.min(maximo ?? 100, puntos))}
              aria-valuemin={0}
              aria-valuemax={maximo ?? 100}
              aria-label={`Puntuación ${nombre}`}
              className="bg-muted-foreground/15 block h-2.5 w-full rounded-sm"
            >
              {/* Azul de puntuación, no el verde de acción; `--score-*` y no `--cota-*`, que en oscuro no llega a 3:1 sobre la pista. */}
              <rect width={`${parte * 100}%`} height="100%" className="fill-[hsl(var(--score-warm))]" />
            </svg>
          )}
          {nota ? (
            <span className="text-tf-micro text-muted-foreground text-right">{nota}</span>
          ) : (
            <span className="tf-tnum text-tf-body min-w-[64px] text-right font-semibold">
              {cifra(puntos)}
              {maximo != null && <span className="text-tf-micro text-muted-foreground font-normal"> de {maximo}</span>}
            </span>
          )}
        </div>
      ))}

      {frases.length > 0 && (
        <ul
          className={cn(
            "text-tf-meta flex flex-col gap-1 text-pretty",
            filas.length > 0 && "text-muted-foreground mt-1",
          )}
        >
          {frases.map((frase) => (
            <li key={frase}>{frase}</li>
          ))}
        </ul>
      )}

      {origenTexto && (
        // Bajo las barras y antes de los avisos: es una nota sobre una de las
        // dimensiones, no una dimensión más ni una alerta.
        <p data-slot="afinidad-origen" className="text-tf-micro text-muted-foreground leading-snug">
          {origenTexto}
        </p>
      )}

      {riesgos && riesgos.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1.5">
          {riesgos.map((flag) => (
            // Aviso y no alarma, como en la cabecera del inspector: un riesgo
            // es algo que leer antes de decidir, no un fallo.
            <Badge key={flag} variant="warning" size="sm">
              {riesgoLabel(flag)}
            </Badge>
          ))}
        </div>
      )}
    </div>
  );
}
