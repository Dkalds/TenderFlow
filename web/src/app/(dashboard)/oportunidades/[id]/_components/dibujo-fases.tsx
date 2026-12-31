import { Sitio } from "@/components/console/sitio";
import { usePursuitKit, resumenKit } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import { GO_NO_GO } from "../../_lib/en-juego";
import { boyaDe, DIQUE_FICHA, fasesDe, type FaseFicha } from "../_lib/fases-ficha";
import { eje, enX, enY } from "../_lib/rio-ficha";
import { TramoRio } from "./tramo-rio";

const VERTICAL = [30, 30, 30, 30, 30, 30];

function useFases(pursuit: Pursuit): FaseFicha[] {
  const kit = usePursuitKit(pursuit.id).data;
  return fasesDe(pursuit, kit && resumenKit(kit));
}

/** Se decidió: el dique deja de pedir nada. */
const esperaDecision = (pursuit: Pursuit) => pursuit.decision === "pending" && pursuit.status !== "withdrawn";

function Fase({ fase, className }: { fase: FaseFicha; className?: string }) {
  return (
    <span className={cn("text-tf-meta block min-w-0", fase.actual && "text-sol", className)}>
      <span
        className={cn(
          "text-tf-body lg:text-tf-lede block",
          fase.actual || fase.hecha ? "font-semibold" : "font-medium",
        )}
      >
        {fase.titulo}
        {fase.hecha ? <span className="sr-only"> (hecha)</span> : null}
      </span>
      {fase.detalle ? <span className="tf-tnum block text-balance">{fase.detalle}</span> : null}
    </span>
  );
}

/** Las seis fases en fila: bajo el río en ancho, solas en tableta. */
export function FasesEnFila({ pursuit, className }: { pursuit: Pursuit; className?: string }) {
  return (
    <nav aria-label="Fase de la oportunidad" className={className}>
      {/* La última es más corta: así la boya cae sobre su fase. */}
      <ol className="grid grid-cols-[repeat(5,minmax(0,1.45fr))_minmax(0,1fr)] items-start gap-3 px-4 pb-4 md:px-6">
        {useFases(pursuit).map((fase) => (
          <li key={fase.key} aria-current={fase.actual ? "step" : undefined} className="lg:text-center">
            <Fase fase={fase} />
          </li>
        ))}
      </ol>
    </nav>
  );
}

/** El dique del Go/No-Go dentro del río: amarillo mientras nadie decide. */
export function Dique({ pursuit }: { pursuit: Pursuit }) {
  return (
    <line
      x1={DIQUE_FICHA}
      x2={DIQUE_FICHA}
      y1={eje(DIQUE_FICHA) - 49}
      y2={eje(DIQUE_FICHA) + 49}
      className={esperaDecision(pursuit) ? "stroke-sol" : "stroke-orilla"}
      strokeWidth="8"
      strokeLinecap="round"
      vectorEffect="non-scaling-stroke"
    />
  );
}

/** Lo que va encima del río tumbado: dónde está la oportunidad y las seis fases. */
export function DibujoFases({ pursuit }: { pursuit: Pursuit }) {
  const boya = boyaDe(pursuit.status);
  return (
    <>
      <span aria-hidden="true">
        <Sitio x={enX(DIQUE_FICHA)} y={enY(eje(DIQUE_FICHA) - 49)}>
          <span
            className={cn(
              "font-display text-tf-lede -mt-2 -translate-x-1/2 -translate-y-full font-semibold whitespace-nowrap",
              esperaDecision(pursuit) ? "text-sol" : "text-orilla",
            )}
          >
            {GO_NO_GO}
          </span>
        </Sitio>
        <Sitio x={enX(boya)} y={enY(eje(boya))}>
          <Boya />
        </Sitio>
      </span>
      <FasesEnFila pursuit={pursuit} className="absolute inset-x-0 bottom-0" />
    </>
  );
}

export function Boya({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "bg-sol border-rail ring-sol size-7 flex-none -translate-1/2 rounded-full border-3 ring-2",
        className,
      )}
    />
  );
}

/** En móvil el río baja por la izquierda y cada fase es una fila. */
export function FasesEnVertical({ pursuit }: { pursuit: Pursuit }) {
  const fases = useFases(pursuit);
  // Retirada, el agua se quedó en la última fase que pisó: ganada o perdida, llegó al final.
  const ultima =
    pursuit.status === "withdrawn"
      ? fases.findLastIndex(({ hecha }) => hecha)
      : fases.findIndex(({ actual }) => actual);
  return (
    <nav aria-label="Fase de la oportunidad">
      <ol className="pb-4">
        {fases.map((fase, i) => (
          <li
            key={fase.key}
            aria-current={fase.actual ? "step" : undefined}
            className="relative grid min-h-15 grid-cols-[7rem_minmax(0,1fr)] items-center"
          >
            <span aria-hidden="true" className="absolute inset-y-0 left-0 w-28">
              <TramoRio anchos={VERTICAL} i={i} seco={i > ultima} />
              {fase.actual ? <Boya className="absolute top-1/2 left-1/2" /> : null}
            </span>
            <Fase fase={fase} className="col-start-2 py-2 pr-4" />
            {fase.key === "go_no_go" ? (
              <span
                aria-hidden="true"
                className={cn(
                  "absolute -bottom-1 left-2 z-1 h-2 w-24 rounded-full",
                  esperaDecision(pursuit) ? "bg-sol" : "bg-orilla",
                )}
              />
            ) : null}
          </li>
        ))}
      </ol>
    </nav>
  );
}
