import { Sitio } from "@/components/console/sitio";
import { Pista } from "@/components/ui/pista";
import type { ChecklistVeredicto } from "@/hooks/use-pursuit-checklist";
import { cn } from "@/lib/utils";
import { loTuyo, MAX_ROTULADOS, sitiosDePuentes, VEREDICTO, type FamiliaEncaje, type Requisito } from "../_lib/encaje";
import { eje, enX } from "../_lib/rio-ficha";
import { TramoRio } from "./tramo-rio";

const LARGO = 88;
const GROSOR = 18;

/**
 * Un puente entero, partido o sin construir. La forma lo dice sin el color, y
 * al lado va siempre escrito. Tumbado es el de móvil, donde el río baja.
 */
function Puente({ veredicto, tumbado = false }: { veredicto: ChecklistVeredicto; tumbado?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      width={tumbado ? LARGO : GROSOR}
      height={tumbado ? GROSOR : LARGO}
      viewBox={tumbado ? `0 0 ${LARGO} ${GROSOR}` : `0 0 ${GROSOR} ${LARGO}`}
      className="flex-none"
    >
      <g transform={tumbado ? `rotate(-90) translate(${-GROSOR} 0)` : undefined}>
        {veredicto === "cumple" ? (
          <>
            <rect width={GROSOR} height={LARGO} rx="4" className="fill-rail-foreground" />
            <path
              d="M0 11h18M0 22h18M0 33h18M0 44h18M0 55h18M0 66h18M0 77h18"
              className="stroke-rail"
              strokeOpacity="0.22"
              strokeWidth="2"
            />
          </>
        ) : veredicto === "no_cumple" ? (
          <path
            d="M4 0h10q4 0 4 4v19q-3-3-6 2-3 5-6 1-3-3-6 1V4q0-4 4-4ZM4 88h10q4 0 4-4V66q-3 3-6-1-3-4-6 1-3 3-6-2v20q0 4 4 4Z"
            className="fill-sol"
          />
        ) : (
          <rect
            x="1"
            y="1"
            width={GROSOR - 2}
            height={LARGO - 2}
            rx="4"
            fill="none"
            className="stroke-rail-foreground"
            strokeWidth="2"
            strokeDasharray="6 4"
          />
        )}
      </g>
    </svg>
  );
}

/** Donde empieza la fila de botones; el agua y los rótulos se colocan desde ahí. */
const ARRIBA = 160;

/**
 * Los puentes sobre el río tumbado. Con el ratón se elige un requisito; con el
 * teclado se hace en la tabla de debajo, que es la misma lista: aquí serían
 * veinte paradas repetidas.
 */
export function DibujoPuentes({
  familias,
  elegido,
  elegir,
}: {
  familias: readonly FamiliaEncaje[];
  elegido: string | undefined;
  elegir: (clave: string) => void;
}) {
  const sitios = sitiosDePuentes(familias.map(({ requisitos }) => requisitos.length));
  const rotulados = familias.reduce((n, { requisitos }) => n + requisitos.length, 0) <= MAX_ROTULADOS;
  return (
    <ul aria-label="Requisitos sobre el río" className="absolute inset-x-0 top-40 bottom-2 flex">
      {familias.map((familia, f) => (
        <li key={familia.clave} className="contents">
          {rotulados ? null : (
            <Sitio x={enX((sitios[f][0] + sitios[f][sitios[f].length - 1]) / 2)} y={0}>
              <span className="text-tf-meta flex h-12 w-[9.6%] flex-none -translate-x-1/2 items-end justify-center text-center leading-4 font-semibold text-balance">
                {familia.etiqueta}
              </span>
            </Sitio>
          )}
          {familia.requisitos.map((requisito, i) => (
            <Pista key={requisito.clave} contenido={rotulados ? null : requisito.item.requisito}>
              <button
                type="button"
                tabIndex={-1}
                aria-pressed={requisito.clave === elegido}
                aria-label={`${requisito.item.requisito}. ${VEREDICTO[requisito.veredicto]}`}
                onClick={() => elegir(requisito.clave)}
                className={cn(
                  "hover:bg-rail-hover aria-pressed:bg-rail-line pointer-events-auto relative min-w-0 flex-1 basis-0 cursor-pointer rounded-xl transition-colors",
                  // Medio `HUECO_FAMILIA` del lienzo, como en `sitiosDePuentes`.
                  !rotulados && i === 0 && "ml-[4.82%]",
                  !rotulados && i === familia.requisitos.length - 1 && "mr-[4.82%]",
                )}
              >
                {rotulados ? (
                  <span className="text-tf-meta absolute inset-x-1 top-0 flex h-12 items-end justify-center leading-4 font-semibold">
                    <span className="line-clamp-3 text-balance wrap-anywhere">{requisito.item.requisito}</span>
                  </span>
                ) : null}
                <Sitio x="50%" y={eje(sitios[f][i]) - LARGO / 2 - ARRIBA}>
                  <span className="-translate-x-1/2">
                    <Puente veredicto={requisito.veredicto} />
                  </span>
                </Sitio>
                {rotulados ? (
                  <span
                    className={cn(
                      "text-tf-meta absolute inset-x-1 bottom-1.5 flex h-12 items-start justify-center leading-4",
                      requisito.veredicto === "no_cumple" ? "text-sol" : "text-rail-muted",
                    )}
                  >
                    <span className="line-clamp-3 text-balance wrap-anywhere">{loTuyo(requisito)}</span>
                  </span>
                ) : null}
              </button>
            </Pista>
          ))}
        </li>
      ))}
    </ul>
  );
}

/** En móvil el río baja y cada requisito es una fila que se abre debajo de su puente. */
export function PuentesEnVertical({
  id,
  familias,
  elegido,
  elegir,
  children,
}: {
  id: string;
  familias: readonly FamiliaEncaje[];
  elegido: string | undefined;
  elegir: (clave: string) => void;
  /** El detalle de un requisito, debajo de su fila. */
  children: (requisito: Requisito) => React.ReactNode;
}) {
  const requisitos = familias.flatMap((familia) => familia.requisitos);
  const anchos = requisitos.map(() => 30);
  return (
    <ol id={id} tabIndex={-1} aria-label="Lo que piden y lo que tienes" className="pb-4 outline-none">
      {requisitos.map((requisito, i) => {
        const abierto = requisito.clave === elegido;
        return (
          <li key={requisito.clave} className="relative">
            <span aria-hidden="true" className="absolute inset-y-0 left-0 w-28">
              <TramoRio anchos={anchos} i={i} />
            </span>
            <button
              type="button"
              aria-expanded={abierto}
              onClick={() => elegir(requisito.clave)}
              className="tf-pressable relative grid min-h-16 w-full cursor-pointer grid-cols-[7rem_minmax(0,1fr)] items-center py-2 pr-4 text-left"
            >
              <span className="grid place-items-center">
                <Puente veredicto={requisito.veredicto} tumbado />
              </span>
              <span className="min-w-0">
                <span className={cn("text-tf-body block font-semibold wrap-anywhere", !abierto && "line-clamp-3")}>
                  {requisito.item.requisito}
                </span>
                <span
                  className={cn(
                    "text-tf-meta block wrap-anywhere",
                    requisito.veredicto === "no_cumple" ? "text-sol" : "text-rail-muted",
                  )}
                >
                  <span className="sr-only">{VEREDICTO[requisito.veredicto]}. </span>
                  {loTuyo(requisito)}
                </span>
              </span>
            </button>
            {abierto ? <div className="relative pr-4 pb-3 pl-28">{children(requisito)}</div> : null}
          </li>
        );
      })}
    </ol>
  );
}
