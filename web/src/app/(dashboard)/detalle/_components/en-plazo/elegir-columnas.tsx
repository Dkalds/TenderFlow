"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Switch } from "@/components/ui/switch";
import { useDensity } from "@/lib/density";
import { cn } from "@/lib/utils";
import { aplica, COLUMNAS } from "../../_lib/en-plazo/catalogo";
import { DE_ENTRADA } from "../../_lib/en-plazo/entrada";
import type { Columna } from "../../_lib/en-plazo/filtros";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { noCaben } from "./columnas";
import { Familias } from "./familias";
import { FileteMenu } from "./menu-columna";

/** Cómo se lee la tabla, que no cambia qué hay en ella: se recuerda en el navegador, no en la URL. */
function OpcionesLectura() {
  const { compact, toggleCompact, repartos, toggleRepartos } = useDensity();
  const opcion = (nombre: string, puesta: boolean, alternar: () => void, className?: string) => (
    <label className={cn("hover:bg-accent text-tf-body flex min-h-8 items-center gap-2 rounded-md px-2", className)}>
      <span className="flex-1">{nombre}</span>
      <Switch checked={puesta} onCheckedChange={alternar} />
    </label>
  );
  return (
    <>
      {/* Por debajo de este ancho los repartos no caben, se pidan o no. */}
      {opcion("Repartos en la cabecera", repartos, toggleRepartos, "max-[1100px]:hidden")}
      {opcion("Filas compactas", compact, toggleCompact)}
    </>
  );
}

/**
 * Qué columnas se ven y en qué orden, y cómo se leen. «Licitación» va siempre la primera;
 * con la ficha al lado puede que no estén todas `enTabla`.
 */
export function MenuColumnas({ mesa, enTabla }: { mesa: Mesa; enTabla: readonly Columna[] }) {
  const { estado, cambiar } = mesa;
  const { columnas, plazo } = estado;
  const deEntrada = DE_ENTRADA[plazo].columnas;
  const porLaFicha = columnas.filter((c) => !enTabla.includes(c));
  const enTableta = noCaben(estado);
  const mover = (columna: Columna, hacia: -1 | 1) => {
    const i = columnas.indexOf(columna);
    const nuevas = [...columnas];
    [nuevas[i], nuevas[i + hacia]] = [nuevas[i + hacia], nuevas[i]];
    cambiar({ columnas: nuevas });
  };
  const ocultas = COLUMNAS.filter((c) => aplica(c, plazo) && !columnas.includes(c));
  const casilla = (columna: Columna, visible: boolean, alMarcar?: () => void) => (
    <label className="text-tf-body flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1.5">
      <Checkbox
        checked={visible}
        onCheckedChange={() => {
          cambiar({ columnas: visible ? columnas.filter((c) => c !== columna) : [...columnas, columna] });
          alMarcar?.();
        }}
      />
      {NOMBRE_COLUMNA[columna]}
    </label>
  );
  return (
    <div>
      <OpcionesLectura />
      <FileteMenu />
      <div className="flex min-h-8 items-center justify-between gap-2 px-2">
        <h2 className="text-tf-body font-semibold">Columnas</h2>
        {columnas.join() !== deEntrada.join() && (
          <Button size="xs" variant="link" onClick={() => cambiar({ columnas: deEntrada })}>
            Volver a las de siempre
          </Button>
        )}
      </div>
      {porLaFicha.length > 0 && (
        <p className="text-tf-meta text-muted-foreground px-2 pb-2">
          Con la ficha al lado no caben todas. Al cerrarla vuelven.
        </p>
      )}
      <ul>
        {columnas.map((columna, i) => (
          <li key={columna} className="hover:bg-accent flex items-center gap-1 rounded-md pr-1 pl-2">
            {casilla(columna, true)}
            {(porLaFicha.includes(columna) || enTableta.includes(columna)) && (
              <span
                className={cn(
                  "text-tf-meta text-muted-foreground flex-none",
                  !porLaFicha.includes(columna) && "lg:hidden",
                )}
              >
                No cabe aquí
              </span>
            )}
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={i === 0}
              aria-label={`Subir ${NOMBRE_COLUMNA[columna]}`}
              onClick={() => mover(columna, -1)}
            >
              <ArrowUp aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={i === columnas.length - 1}
              aria-label={`Bajar ${NOMBRE_COLUMNA[columna]}`}
              onClick={() => mover(columna, 1)}
            >
              <ArrowDown aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
      {ocultas.length > 0 && (
        <>
          <FileteMenu />
          <Familias opciones={ocultas} buscar="una columna">
            {(columna, vaciar) => (
              <div className="hover:bg-accent flex items-center rounded-md px-2">{casilla(columna, false, vaciar)}</div>
            )}
          </Familias>
        </>
      )}
    </div>
  );
}
