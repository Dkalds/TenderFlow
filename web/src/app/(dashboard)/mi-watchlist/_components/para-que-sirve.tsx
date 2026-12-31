import type * as React from "react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { cn } from "@/lib/utils";

const PASOS: { titulo: string; texto: string; dibujo: React.ReactNode }[] = [
  {
    titulo: "Te enteras el primero",
    texto: "Lo nuevo se enciende en amarillo y te avisamos: cada 4 horas, cada día o cada semana, como prefieras.",
    dibujo: (
      <>
        <path d="M30 96L120 71V121Z" className="fill-rio-1" />
        <path d="M120 71L240 38V154L120 121Z" className="fill-rio-2" />
        <path d="M240 38L420-12V204L240 154Z" className="fill-rio-3" />
        <rect x="22" y="88" width="16" height="16" rx="2" className="fill-sol" />
        <path d="M22 104H38L42 150H18Z" className="fill-rail-foreground" />
        <Puntos
          sitios={[
            [150, 92],
            [200, 112],
            [262, 74, true],
            [318, 116],
            [352, 60, true],
            [392, 102, true],
          ]}
        />
      </>
    ),
  },
  {
    titulo: "Te avisa si algo cambia",
    texto: "Guarda una licitación con la estrella y te decimos si se mueve el plazo, el importe o el estado.",
    dibujo: (
      <>
        <path d="M0 75H420M60 65V85M135 65V85M210 65V85M285 65V85M360 65V85" className="stroke-orilla/40 stroke-2" />
        <circle cx="135" cy="75" r="9" className="fill-rail stroke-rail-foreground stroke-2" />
        <path
          d="M148 75H268M258 65L269 75L258 85"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="stroke-sol fill-none stroke-4"
        />
        <Puntos sitios={[[288, 75, true]]} />
      </>
    ),
  },
  {
    titulo: "De aquí a la oferta",
    texto: "Si encaja, la abres como oportunidad con un clic. Si no, la descartas y no vuelve a salir.",
    dibujo: (
      <>
        <path
          d="M0 58C70 52 110 60 170 66S300 40 420 30V122C300 112 230 92 170 88S70 98 0 94Z"
          className="fill-rio-1"
        />
        <path d="M0 68C70 64 110 70 170 73S300 58 420 52V102C300 94 230 84 170 81S70 86 0 84Z" className="fill-rio-2" />
        <Puntos
          sitios={[
            [60, 76],
            [120, 78],
            [210, 76, true],
            [320, 74],
            [376, 80],
          ]}
        />
      </>
    ),
  },
];

function Puntos({ sitios }: { sitios: [x: number, y: number, espera?: boolean][] }) {
  return sitios.map(([x, y, espera]) => (
    <circle
      key={x}
      cx={x}
      cy={y}
      r={espera ? 9 : 6}
      className={cn("stroke-rail stroke-2", espera ? "fill-sol" : "fill-rail-foreground")}
    />
  ));
}

/** Lo que ve quien entra por primera vez, en lugar de una lista vacía. */
export function ParaQueSirve() {
  return (
    <section aria-label="Para qué sirve" className="grid gap-4 md:grid-cols-3">
      {PASOS.map(({ titulo, texto, dibujo }) => (
        <article key={titulo} className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
          <svg viewBox="0 0 420 150" aria-hidden="true" className="bg-rail block h-auto w-full">
            {dibujo}
          </svg>
          <div className="p-4">
            <h2 className="font-display text-tf-title font-semibold">{titulo}</h2>
            <p className="text-tf-body mt-1 text-pretty">{texto}</p>
          </div>
        </article>
      ))}
    </section>
  );
}
