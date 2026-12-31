import { Sitio } from "@/components/console/sitio";
import { Pista } from "@/components/ui/pista";
import { cn } from "@/lib/utils";
import { centroDe, MARGEN_DIAS, rotuloDe, type Columna, type DocumentoOferta } from "../_lib/dias-oferta";
import { eje, LIENZO } from "../_lib/rio-ficha";
import { TramoRio } from "./tramo-rio";

/** Un documento: en blanco y con su marca cuando está listo, en hueco mientras falta. */
function Hoja({ listo, className }: { listo: boolean; className?: string }) {
  return (
    <svg aria-hidden="true" width="28" height="34" viewBox="0 0 28 34" className={cn("flex-none", className)}>
      {listo ? (
        <>
          <path d="M3 1.5h15l8 8v23H3z" className="fill-rail-foreground" />
          <path
            d="m9 20 4 4 7-9"
            fill="none"
            className="stroke-rio-2"
            strokeWidth="3"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </>
      ) : (
        <path
          d="M3 1.5h15l8 8v23H3zM9 17h7M9 24h10"
          className="fill-rail stroke-sol"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
    </svg>
  );
}

/** Los que nadie ha fechado, en un montón. */
function SinFecha({ cuantos, className }: { cuantos: number; className?: string }) {
  if (cuantos === 1) return <Hoja listo={false} className={className} />;
  return (
    <svg aria-hidden="true" width="36" height="42" viewBox="0 0 36 42" className={cn("flex-none", className)}>
      {[8, 4, 0].map((corrido) => (
        <path
          key={corrido}
          d="M3 1.5h15l8 8v23H3z"
          transform={`translate(${corrido} ${8 - corrido})`}
          className="fill-rail stroke-sol"
          strokeWidth="2"
          strokeLinejoin="round"
        />
      ))}
    </svg>
  );
}

const nombreDe = ({ nombre, listo }: DocumentoOferta) => `${nombre}, ${listo ? "listo" : "pendiente"}`;

export interface Dias {
  columnas: readonly Columna[];
  /** Los pendientes sin fecha: van con lo de hoy, que es cuando hay que ponérsela. */
  sinFecha: number;
  /** La hora del cierre, si se publicó. */
  hora: string | null;
  /** Lleva a la fila de un documento o, sin él, a la lista. */
  ir: (documento?: DocumentoOferta) => void;
}

/** Dónde acaba el plazo, dentro del río. */
export function Puerto() {
  const x = LIENZO.ancho - MARGEN_DIAS;
  return (
    <line
      x1={x}
      x2={x}
      y1={eje(x) - 45}
      y2={eje(x) + 45}
      className="stroke-sol"
      strokeWidth="9"
      strokeLinecap="round"
      vectorEffect="non-scaling-stroke"
    />
  );
}

/** Más hojas no caben en un día. */
const HOJAS = 3;

/**
 * Los días sobre el río tumbado. Con el ratón, cada hoja lleva a su fila; con el
 * teclado se hace en la lista de debajo, que es la misma: aquí serían paradas
 * repetidas.
 */
export function DibujoDias({ columnas, sinFecha, hora, ir }: Dias) {
  const boton =
    "hover:bg-rail-hover pointer-events-auto grid h-11 min-w-8 cursor-pointer place-items-center rounded-md";
  return (
    <ol aria-label="Días que quedan" className="absolute inset-y-0 right-[1.78%] left-[1.78%] flex">
      {columnas.map((columna, i) => {
        const { titulo, detalle } = rotuloDe(columna, i === 0);
        const ultima = i === columnas.length - 1;
        const { documentos } = columna;
        const monton = i === 0 && sinFecha > 0;
        const encima = [...documentos.map(({ nombre }) => nombre), ...(monton ? [`${sinFecha} sin fecha`] : [])].join(
          ", ",
        );
        return (
          <li key={columna.desde} className="relative min-w-0 flex-1 basis-0">
            <span className="text-tf-meta absolute inset-x-0 top-43 flex h-10 flex-col items-center justify-end text-center leading-4">
              {ultima ? <span className="font-medium">Presentar</span> : null}
              <span className={cn("text-balance wrap-anywhere", ultima ? "line-clamp-1" : "line-clamp-2")}>
                {encima}
              </span>
            </span>
            <Sitio x="50%" y={eje(centroDe(i, columnas.length)) - 22}>
              <span className="flex -translate-x-1/2 items-center">
                {documentos.slice(0, HOJAS).map((documento) => (
                  <Pista key={documento.clave} contenido={documento.nombre}>
                    <button
                      type="button"
                      tabIndex={-1}
                      aria-label={nombreDe(documento)}
                      onClick={() => ir(documento)}
                      className={boton}
                    >
                      <Hoja listo={documento.listo} />
                    </button>
                  </Pista>
                ))}
                {documentos.length > HOJAS ? (
                  <span className="tf-tnum text-tf-body pl-1 font-semibold">+{documentos.length - HOJAS}</span>
                ) : null}
                {monton ? (
                  <button
                    type="button"
                    tabIndex={-1}
                    aria-label={`${sinFecha} sin fecha: ver la lista`}
                    onClick={() => ir()}
                    className={cn(boton, "ml-1")}
                  >
                    <SinFecha cuantos={sinFecha} />
                  </button>
                ) : null}
              </span>
            </Sitio>
            <span
              className={cn(
                "text-tf-meta absolute inset-x-0 top-80 text-center leading-4",
                columna.laborables === 0 && "text-rail-muted",
              )}
            >
              <strong
                className={cn("text-tf-body block font-semibold text-balance", (i === 0 || ultima) && "text-sol")}
              >
                {titulo}
              </strong>
              {detalle}
              {ultima && hora ? <span className="block">{hora}</span> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** En móvil el río baja, y cada día es una fila con lo suyo. */
export function DiasEnVertical({ columnas, sinFecha, hora, ir }: Dias) {
  const anchos = columnas.map(({ laborables, dias }) => 7 + (27 * laborables) / dias);
  const boton = "tf-pressable text-tf-body flex min-h-11 w-full cursor-pointer items-center gap-2 text-left";
  return (
    <ol aria-label="Días que quedan" className="pb-4">
      {columnas.map((columna, i) => {
        const { titulo, detalle } = rotuloDe(columna, i === 0);
        const ultima = i === columnas.length - 1;
        return (
          <li
            key={columna.desde}
            className={cn(
              "relative grid grid-cols-[7rem_5rem_minmax(0,1fr)] items-center pr-4",
              columna.laborables > 0 ? "min-h-16" : "min-h-11",
            )}
          >
            <span aria-hidden="true" className="absolute inset-y-0 left-0 w-28">
              <TramoRio anchos={anchos} i={i} />
              {ultima ? <span className="bg-sol absolute bottom-0 left-2 h-2 w-24 rounded-full" /> : null}
            </span>
            <span
              className={cn("text-tf-meta col-start-2 pr-2 leading-4", columna.laborables === 0 && "text-rail-muted")}
            >
              <strong className={cn("text-tf-body block leading-5 font-semibold", (i === 0 || ultima) && "text-sol")}>
                {titulo}
              </strong>
              {detalle}
            </span>
            <span className="min-w-0">
              {columna.documentos.map((documento) => (
                <button
                  key={documento.clave}
                  type="button"
                  aria-label={nombreDe(documento)}
                  onClick={() => ir(documento)}
                  className={boton}
                >
                  <Hoja listo={documento.listo} className="h-7 w-6" />
                  <span className="line-clamp-2 min-w-0 wrap-anywhere">{documento.nombre}</span>
                </button>
              ))}
              {i === 0 && sinFecha > 0 ? (
                <button type="button" onClick={() => ir()} className={boton}>
                  <SinFecha cuantos={sinFecha} className={sinFecha === 1 ? "h-7 w-6" : "h-8 w-7"} />
                  {sinFecha} sin fecha
                </button>
              ) : null}
              {ultima ? (
                <span className="text-tf-body text-sol block py-2 font-semibold">
                  {hora ? `Presentar, ${hora}` : "Presentar"}
                </span>
              ) : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
