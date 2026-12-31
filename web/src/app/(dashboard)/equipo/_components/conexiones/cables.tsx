"use client";

/**
 * La marca y un cable hasta cada programa: enchufado si responde, roto si no, colgando si
 * está en pausa. El dibujo es de adorno: cada enchufe dice su estado con palabras, y en
 * móvil, donde no cabe, quedan solo los enchufes.
 */

import { Plus } from "lucide-react";
import type { WebhookOut } from "@/hooks/use-webhooks";
import { MARCA_SIMBOLO, MARCA_VIEWBOX } from "@/lib/marca";
import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import { dondeLlega, ESTADO, type Estado, estadoDe, nombreConexion } from "../../_lib/conexiones";

/** De un enchufe al siguiente, y el alto de cada uno: van con `h-18` y `gap-4`. */
const PASO = 88;
const ALTO = 72;
/** La marca mide 176 (`size-44`). */
const MITAD_MARCA = 88;

export function Cables({
  conexiones,
  abierta,
  nueva,
  probando,
  onAbrir,
  onNueva,
}: {
  conexiones: readonly WebhookOut[];
  abierta: number | null;
  /** Se está dando de alta otra. */
  nueva: boolean;
  /** La que tiene una prueba en camino. */
  probando: number | null;
  onAbrir: (id: number) => void;
  onNueva: () => void;
}) {
  const n = conexiones.length;
  const centro = Math.max(MITAD_MARCA, (n * PASO - (PASO - ALTO)) / 2);
  const separacion = Math.min(22, 90 / Math.max(1, n - 1));
  return (
    <div className="flex min-h-44">
      <div aria-hidden="true" className="relative min-w-0 flex-1 max-md:hidden">
        {conexiones.map((conexion, i) => (
          <Cable
            key={conexion.id}
            estado={estadoDe(conexion)}
            // Salen juntos del borde de la marca y se abren hasta su enchufe.
            sale={centro + (i - (n - 1) / 2) * separacion}
            llega={i * PASO + ALTO / 2}
            probando={probando === conexion.id}
          />
        ))}
        <svg
          viewBox={MARCA_VIEWBOX}
          ref={medidas({ top: `${centro - MITAD_MARCA}px` })}
          className="fill-rail-foreground absolute left-0 size-44"
        >
          <path d={MARCA_SIMBOLO} />
        </svg>
      </div>
      <ul className="flex w-full flex-col gap-2 md:w-72 md:gap-4 2xl:w-80">
        {conexiones.map((conexion) => (
          <li key={conexion.id}>
            <Enchufe conexion={conexion} abierta={abierta === conexion.id} onAbrir={onAbrir} />
          </li>
        ))}
        <li>
          <button
            type="button"
            aria-pressed={nueva}
            onClick={onNueva}
            className={cn(
              "text-tf-body flex h-16 w-full cursor-pointer items-center justify-center gap-2 rounded-md border-2 border-dashed font-medium transition-colors md:h-18",
              nueva
                ? "border-rail-foreground text-rail-foreground bg-rail-hover"
                : "border-rail-muted text-rail-foreground hover:bg-rail-hover",
            )}
          >
            <Plus aria-hidden="true" className="size-5" />
            {n ? "Conectar otro" : "Conectar un programa"}
          </button>
        </li>
      </ul>
    </div>
  );
}

const TINTA: Record<Estado, string> = {
  bien: "text-orilla",
  sinProbar: "text-rail-foreground",
  rota: "text-sol",
  parada: "text-sol",
  pausa: "text-rail-muted",
};

function Enchufe({
  conexion,
  abierta,
  onAbrir,
}: {
  conexion: WebhookOut;
  abierta: boolean;
  onAbrir: (id: number) => void;
}) {
  const estado = estadoDe(conexion);
  const pide = estado === "rota" || estado === "parada";
  return (
    <button
      type="button"
      aria-pressed={abierta}
      onClick={() => onAbrir(conexion.id)}
      className={cn(
        "text-tf-body flex h-16 w-full cursor-pointer items-center justify-between gap-3 rounded-md px-4 text-left transition-colors md:h-18",
        abierta ? "bg-rail-foreground text-rail" : "bg-rail-hover text-rail-foreground hover:bg-cumbre-honda",
        pide && !abierta && "ring-sol ring-2 ring-inset",
      )}
    >
      <span className="min-w-0">
        <strong className="font-display text-tf-lede block truncate font-semibold">{nombreConexion(conexion)}</strong>{" "}
        <span className="block truncate">{dondeLlega(conexion)}</span>
      </span>{" "}
      <span
        className={cn(
          "flex-none font-semibold",
          !abierta ? TINTA[estado] : pide && "bg-sol text-sol-foreground rounded-sm px-2 py-0.5",
        )}
      >
        {ESTADO[estado]}
      </span>
    </button>
  );
}

/**
 * Un cable, de la marca (izquierda) al enchufe (derecha). El trazo se estira con la
 * pantalla sin deformarse; las puntas, que sí se deformarían, son dibujos sueltos.
 */
function Cable({ estado, sale, llega, probando }: { estado: Estado; sale: number; llega: number; probando: boolean }) {
  const enchufado = estado === "bien" || estado === "sinProbar";
  const roto = estado === "rota";
  const color = enchufado ? "text-cumbre-cima" : roto ? "text-sol" : "text-rail-muted";
  const curva = `M0 ${sale}C45 ${sale} 52 ${llega} 100 ${llega}`;
  const trazos = enchufado
    ? [curva]
    : roto
      ? [
          `M0 ${sale}C18 ${sale} 26 ${sale - 12} 40 ${sale - 3}`,
          `M100 ${llega}C84 ${llega} 74 ${llega + 2} 62 ${llega + 12}`,
        ]
      : [`M0 ${sale}C32 ${sale} 42 ${llega - 6} 64 ${llega + 2}S82 ${llega + 14} 86 ${llega + 24}`];
  return (
    // Nace bajo la mitad derecha de la marca, que se dibuja encima, y acaba donde empieza el enchufe.
    <div className={cn("absolute inset-y-0 right-6 left-36", color, probando && "motion-safe:animate-pulse")}>
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        className="absolute inset-x-0 top-0 h-[100px] w-full overflow-visible"
      >
        {trazos.map((d) => (
          <path
            key={d}
            d={d}
            vectorEffect="non-scaling-stroke"
            className="fill-none stroke-current stroke-8"
            strokeLinecap="round"
          />
        ))}
        {estado === "bien" ? (
          <path
            d={curva}
            vectorEffect="non-scaling-stroke"
            className="stroke-rail-foreground fill-none stroke-3"
            strokeLinecap="round"
            strokeDasharray="2 26"
          />
        ) : null}
      </svg>
      {roto ? (
        <>
          <Punta x="40%" y={sale - 3} d="M0 0l16-9M0 0l19 1M0 0l14 11" />
          <Punta x="62%" y={llega + 12} d="M0 0l-16-4M0 0l-17 6M0 0l-11 14" />
          <Punta x="51%" y={(sale + llega) / 2 - 24} d="M-12 0l-7-15M0-4l2-17M12 1l10-13" />
          <Punta x="100%" y={llega} d="M0 0h24" grueso />
        </>
      ) : enchufado ? (
        <Punta x="100%" y={llega} d="M2-9v18M12-5h10M12 5h10" enchufe />
      ) : (
        <Punta x="86%" y={llega + 24} d="M-6 8l14-6" enchufe />
      )}
    </div>
  );
}

function Punta({ x, y, d, grueso, enchufe }: { x: string; y: number; d: string; grueso?: boolean; enchufe?: boolean }) {
  return (
    <svg
      width="1"
      height="1"
      ref={medidas({ left: x, top: `${y}px` })}
      className={cn("absolute overflow-visible", enchufe && "text-rail-foreground")}
    >
      <path
        d={d}
        strokeLinecap="round"
        className={cn("fill-none stroke-current", grueso ? "stroke-8" : enchufe ? "stroke-3" : "stroke-2")}
      />
      {enchufe ? <Clavija colgando={d.startsWith("M-6")} /> : null}
    </svg>
  );
}

/** El cuerpo del enchufe: derecho en su toma, o vencido al final de un cable que cuelga. */
function Clavija({ colgando }: { colgando: boolean }) {
  return colgando ? (
    <path d="M-12 4l20-8 7 17-20 8z" className="fill-rail-muted" />
  ) : (
    <path d="M0-10h12v20H0z" className="fill-rail-foreground" />
  );
}
