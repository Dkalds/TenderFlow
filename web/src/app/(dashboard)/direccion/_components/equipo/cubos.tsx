/**
 * Un cubo por persona: lo que le cabe es el cubo y sus ofertas lo llenan, abajo la
 * que antes cierra. Lo que asoma por arriba es lo que hay que pasar a otra.
 */
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import {
  bloquesDe,
  cierra,
  DIAS_URGENTE,
  estadoDe,
  estaLibre,
  horas,
  nombreBloque,
  type Bloque,
  type Columna,
} from "../../_lib/equipo";
import { Muestra } from "../detalle/capa";

/** Con menos alto no caben las dos líneas de texto: 44 de los 440 px del dibujo. */
const ALTO_DOS_LINEAS = 10.5;

function Pieza({
  bloque,
  quien,
  activo,
  onElegir,
}: {
  bloque: Bloque;
  quien: string;
  activo: boolean;
  onElegir: () => void;
}) {
  const nombre = nombreBloque(bloque);
  const varias = bloque.ofertas.length > 1;
  const conDosLineas = bloque.alto >= ALTO_DOS_LINEAS;
  return (
    <li className="w-full flex-none px-0.75 pt-0.75 md:px-1.5" ref={medidas({ height: `${bloque.alto}%` })}>
      <button
        type="button"
        aria-pressed={activo}
        aria-label={`${nombre}, ${horas(bloque.horas)}, ${varias ? "la primera " : ""}cierra ${cierra(bloque.dias)}. ${quien}`}
        onClick={onElegir}
        className={cn(
          "text-tf-micro md:text-tf-body flex size-full flex-col justify-center overflow-hidden rounded-md px-0.5 text-center hover:brightness-110 md:px-3 md:text-left",
          bloque.dias <= DIAS_URGENTE ? "bg-sol text-sol-foreground" : "bg-primary text-primary-foreground",
          activo && "ring-3 ring-current ring-inset",
        )}
      >
        {/* En móvil la segunda línea es para el nombre: en una, todos eran «Ayuntamiento de…». */}
        <span
          className={cn(
            "w-full truncate font-semibold",
            conDosLineas && "max-md:line-clamp-2 max-md:whitespace-normal",
          )}
        >
          {nombre}
        </span>
        {conDosLineas ? (
          <span className="tf-tnum w-full truncate max-md:hidden">
            {formatNumber(bloque.horas)} h · {varias ? "la primera, " : ""}
            {cierra(bloque.dias)}
          </span>
        ) : null}
      </button>
    </li>
  );
}

export function Cubos({
  columnas,
  total,
  elegido,
  onElegir,
  onPonerHoras,
}: {
  columnas: Columna[];
  total: number;
  elegido: string | undefined;
  onElegir: (clave: string) => void;
  onPonerHoras: (userId: number) => void;
}) {
  return (
    <ul className="-mx-2 flex overflow-x-auto px-0 pb-1 md:-mx-1.5" aria-label="Reparto por persona">
      {columnas.map((columna) => {
        const { user_id, nombre, disponibles, libres } = columna;
        const pasado = libres != null && libres < 0;
        const estado = estadoDe(columna);
        return (
          <li key={user_id ?? "nadie"} className="flex min-w-17 flex-1 flex-col px-0.5 text-center md:min-w-42 md:px-2">
            <div className="order-last mt-4 min-w-0">
              <h3 className="font-display text-tf-body md:text-tf-title leading-tight font-semibold break-words hyphens-auto">
                {nombre}
              </h3>
              {user_id != null && disponibles == null ? (
                <button
                  type="button"
                  onClick={() => onPonerHoras(user_id)}
                  className="text-tf-meta md:text-tf-body text-primary diana-tactil underline underline-offset-2"
                >
                  {estado}
                </button>
              ) : (
                <p
                  className={cn(
                    "text-tf-meta md:text-tf-body tf-tnum",
                    pasado || user_id == null
                      ? "text-warning font-semibold"
                      : estaLibre(columna)
                        ? "font-semibold"
                        : "text-muted-foreground",
                  )}
                >
                  {estado}
                </p>
              )}
            </div>
            <div className="relative h-80 md:h-110">
              <span
                aria-hidden="true"
                className={cn(
                  "absolute inset-x-0 -bottom-0.75 border-3 border-t-0",
                  disponibles == null
                    ? "border-muted-foreground border-x-0 border-dashed"
                    : cn(
                        "rounded-b-xl",
                        pasado ? "border-warning" : "border-foreground",
                        estaLibre(columna) ? "bg-estrato-2" : "bg-foreground/8",
                      ),
                )}
                ref={medidas({ height: `calc(${((disponibles ?? 0) / total) * 100}% + 0.1875rem)` })}
              />
              <ul className="relative flex h-full flex-col-reverse">
                {bloquesDe(columna, total).map((bloque) => (
                  <Pieza
                    key={bloque.clave}
                    bloque={bloque}
                    // De varias, las tareas: alguna puede llevarla otra persona.
                    quien={
                      bloque.ofertas.length > 1
                        ? `Sus tareas ${user_id == null ? "no son de nadie" : `son de ${nombre}`}`
                        : user_id == null
                          ? "No la lleva nadie"
                          : `La lleva ${nombre}`
                    }
                    activo={bloque.clave === elegido}
                    onElegir={() => onElegir(bloque.clave)}
                  />
                ))}
              </ul>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function Leyenda() {
  return (
    <>
      <Muestra className="bg-sol size-4 rounded-sm">Cierra en {DIAS_URGENTE} días o menos</Muestra>
      <Muestra className="bg-primary size-4 rounded-sm">Más adelante</Muestra>
      <Muestra className="border-foreground h-3.5 w-4.5 rounded-b-md border-3 border-t-0">
        Lo que le cabe a cada persona
      </Muestra>
    </>
  );
}
