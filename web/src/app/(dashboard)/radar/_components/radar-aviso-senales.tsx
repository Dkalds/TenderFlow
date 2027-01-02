"use client";

import dynamic from "next/dynamic";
import * as React from "react";
import { Aviso } from "@/components/console/panel";
import { faltaPerfil, type ScoringSignals } from "@/hooks/use-radar";
import { cn } from "@/lib/utils";

/** Solo lo descarga quien lo ve. Sin `ssr: false`, al cargarse volvería el esqueleto de la pantalla entera. */
const PedirTecnologias = dynamic(
  () => import("../../equipo/_components/pedir-tecnologias").then((m) => m.PedirTecnologias),
  { ssr: false },
);

interface Props {
  signals: ScoringSignals | null | undefined;
}

/** Mientras la puntuación no mida el encaje, qué vende la empresa se pregunta encima de la lista. */
export function RadarPidePerfil({ signals, onGuardado }: Props & { onGuardado: () => void }) {
  if (!faltaPerfil(signals)) return null;
  // Abierto, si no cabe se desplaza por dentro: la lista cede primero.
  return <PedirTecnologias onGuardado={onGuardado} className="min-h-11 overflow-y-auto" />;
}

/**
 * Qué se le dice al usuario cuando el ranking avisa de que el score va cojo.
 *
 * No es decoración: una señal caída puntúa igual que una sin datos —todas las
 * filas neutrales en esa dimensión— y el ranking sigue pareciendo sano. La
 * señal de margen estuvo muerta semanas por ese motivo. El `detalle` describe
 * la consecuencia para quien decide, no el fallo técnico; el `corto` es lo que
 * cabe en una línea cuando hay varias.
 */
const AVISOS = {
  competencia: {
    corto: "sin histórico de competencia",
    detalle: "sin histórico de competencia: esa dimensión puntúa neutra",
  },
  margen: { corto: "sin predicción de baja", detalle: "sin predicción de baja: esa dimensión puntúa neutra" },
  percentiles: {
    corto: "importe frente a todo el histórico",
    detalle: "el importe se compara contra el histórico completo, no contra el mercado abierto",
  },
  perfil: {
    corto: "sin tus pesos",
    detalle: "no se pudo cargar tu perfil: el orden usa temporalmente los pesos globales",
  },
  anulacion: {
    corto: "sin tasa de anulación",
    detalle: "no se pudo leer la tasa de anulación por órgano: ningún expediente lleva esa penalización",
  },
} as const;

function avisosDe(signals: ScoringSignals): (keyof typeof AVISOS)[] {
  const avisos: (keyof typeof AVISOS)[] = [];
  if (signals.competencia !== "ok") avisos.push("competencia");
  if (signals.margen !== "ok") avisos.push("margen");
  if (signals.percentiles_fuente !== "universo_vivo") avisos.push("percentiles");
  if (signals.perfil !== "ok") avisos.push("perfil");
  // F1.4: `apagada` es una decisión del perfil, no una avería; solo `error` avisa.
  if (signals.anulacion_organo === "error") avisos.push("anulacion");
  return avisos;
}

/**
 * Todo lo que no funcionó al puntuar, en **una sola banda** bajo los controles:
 * varias empujaban la primera licitación 110 px a 1440. Sin nada que avisar no hay
 * banda. Que falte el perfil no es una avería: lo pide `RadarPidePerfil`, encima.
 */
export function RadarAvisoSenales({ signals }: Props) {
  const [entero, setEntero] = React.useState(false);
  const listaId = React.useId();
  const avisos = signals ? avisosDe(signals) : [];
  if (avisos.length === 0) return null;

  const varios = avisos.length > 1;
  return (
    <Aviso
      tone="warning"
      variant="banda"
      className={cn(
        "flex-none px-4 md:px-3.5",
        // En móvil, plegado, una sola línea con su «Ver detalle» al lado: lo demás está al desplegarlo.
        varios &&
          !entero &&
          "max-md:flex-nowrap max-md:items-center max-md:py-1.5 max-md:[&>div:last-child]:basis-auto max-md:[&>div:last-child]:pl-0",
      )}
      action={
        varios && (
          <button
            type="button"
            aria-expanded={entero}
            aria-controls={listaId}
            onClick={() => setEntero((valor) => !valor)}
            className="text-primary min-h-6 cursor-pointer font-medium hover:underline md:-my-1"
          >
            {entero ? "Ocultar detalle" : "Ver detalle"}
          </button>
        )
      }
    >
      <p className={cn(varios && !entero && "max-md:truncate")}>
        <span className="font-semibold">Score incompleto:</span>{" "}
        {varios ? avisos.map((clave) => AVISOS[clave].corto).join(" · ") : AVISOS[avisos[0]].detalle}.
      </p>
      {varios && (
        <ul id={listaId} hidden={!entero} className="text-muted-foreground mt-1.5 list-disc space-y-0.5 pl-4">
          {avisos.map((clave) => (
            <li key={clave} className="first-letter:uppercase">
              {AVISOS[clave].detalle}.
            </li>
          ))}
        </ul>
      )}
    </Aviso>
  );
}
