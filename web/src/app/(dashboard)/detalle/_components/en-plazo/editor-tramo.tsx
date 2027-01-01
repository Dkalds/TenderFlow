"use client";

import { useEffect, useEffectEvent, useId } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { InputImporte } from "@/components/ui/input-importe";
import { useValorDiferido } from "@/hooks/use-valor-diferido";
import { cn } from "@/lib/utils";
import { conTramo, diaDeNumero, diaNumero, pasa, type Magnitud, type Tramo } from "../../_lib/en-plazo/filtros";
import { cuantas } from "../../_lib/en-plazo/orden";
import type { Mesa } from "../../_hooks/use-mesa";
import { CAMPO_DE_MENU } from "./columnas";
import { PerfilTramo } from "./perfil-tramo";

/** Los tramos que se piden una y otra vez. */
function atajos(m: Magnitud, hoy: number): readonly (readonly [string, Tramo])[] {
  switch (m) {
    case "importe":
      return [
        ["100 mil € o más", [1e5, null]],
        ["500 mil € o más", [5e5, null]],
        ["1 M € o más", [1e6, null]],
      ];
    case "cierre":
      return [
        ["Hoy", [null, hoy]],
        ["En 7 días", [null, hoy + 7]],
        ["En 15 días", [null, hoy + 15]],
        ["Con más de 15", [hoy + 16, null]],
      ];
    case "score":
      return [
        ["75 o más", [75, null]],
        ["50 o más", [50, null]],
      ];
    default:
      return [
        ["Hoy", [hoy, null]],
        ["Últimos 7 días", [hoy - 7, null]],
        ["Último mes", [hoy - 30, null]],
      ];
  }
}

const acotado = (texto: string) => (texto === "" ? null : Math.max(0, Math.min(100, Number(texto))));

/** Un año a medio escribir («0002» camino de 2027) es una fecha válida para el navegador. */
const PRIMER_DIA = diaNumero("2000-01-01")!;

function Extremo({
  m,
  rotulo,
  valor,
  hoy,
  onCambiar,
}: {
  m: Magnitud;
  rotulo: "Desde" | "Hasta";
  valor: number | null;
  hoy: number;
  onCambiar: (valor: number | null) => void;
}) {
  const id = useId();
  // En plazo nada cierra antes de hoy: aplicarlo cambiaría esta lista por la de las cerradas.
  const primero = m === "cierre" ? hoy : m === "publicacion" ? PRIMER_DIA : 0;
  // Al dejar de teclear: por tecla, «100000» eran seis filtros y seis pasos que deshacer.
  const campo = useValorDiferido(valor, (v) => (v == null || v >= primero ? onCambiar(v) : undefined), 400);
  const aplicar = () => campo.aplicarYa(campo.valor);
  // Cerrar el menú antes de que venza la espera no puede perder lo escrito.
  const alCerrar = useEffectEvent(aplicar);
  useEffect(() => () => alCerrar(), []);
  const comunes = {
    id,
    onBlur: aplicar,
    onKeyDown: (event: React.KeyboardEvent) => {
      if (event.key === "Enter") aplicar();
    },
  };
  const pasado = m === "cierre" && campo.valor != null && campo.valor >= PRIMER_DIA && campo.valor < hoy;
  return (
    <div className="min-w-0 flex-1">
      <label htmlFor={id} className="text-tf-micro text-muted-foreground mb-1 block">
        {rotulo}
      </label>
      {m === "importe" ? (
        <InputImporte
          {...comunes}
          valor={campo.valor}
          onCambiar={campo.cambiar}
          placeholder="€"
          className={CAMPO_DE_MENU}
        />
      ) : m === "score" ? (
        <Input
          {...comunes}
          type="number"
          min={0}
          max={100}
          value={campo.valor ?? ""}
          onChange={(event) => campo.cambiar(acotado(event.target.value))}
          className={CAMPO_DE_MENU}
        />
      ) : (
        <Input
          {...comunes}
          type="date"
          value={campo.valor == null ? "" : diaDeNumero(campo.valor)}
          onChange={(event) => campo.cambiar(diaNumero(event.target.value))}
          aria-invalid={pasado || undefined}
          aria-describedby={pasado ? `${id}-pasado` : undefined}
          className={cn("aria-invalid:border-destructive", CAMPO_DE_MENU)}
        />
      )}
      {pasado && (
        <p id={`${id}-pasado`} className="text-tf-micro text-destructive mt-1">
          Ese día ya pasó
        </p>
      )}
    </div>
  );
}

/** Acotar una columna de cifras o fechas: arrastrando el reparto, con un atajo o escribiendo los extremos. */
export function EditorTramo({ mesa, m, className }: { mesa: Mesa; m: Magnitud; className?: string }) {
  const { filas, estado, filtros, hoy, filtrar, cambiar } = mesa;
  const tramo = estado.filtros.tramos[m];
  const [desde, hasta] = tramo;
  const sinImporte =
    m === "importe" ? filas.filter((f) => f.medidas.importe == null && pasa(f, filtros, "importe")).length : 0;

  return (
    <div className={cn("space-y-3 px-1", className)}>
      <PerfilTramo mesa={mesa} m={m} holgado />
      <div className="flex flex-wrap gap-1.5">
        {atajos(m, hoy).map(([nombre, atajo]) => {
          const puesto = atajo[0] === desde && atajo[1] === hasta;
          return (
            <Button
              key={nombre}
              size="xs"
              variant={puesto ? "tinted" : "quiet"}
              aria-pressed={puesto}
              className="max-md:h-11 max-md:px-3"
              onClick={() => filtrar(conTramo(estado.filtros, m, puesto ? [null, null] : atajo))}
            >
              {nombre}
            </Button>
          );
        })}
      </div>
      {/* Con `key`: lo que queda por aplicar en una columna no puede pasar a la siguiente. */}
      <div key={m} className="flex gap-2">
        <Extremo
          m={m}
          rotulo="Desde"
          hoy={hoy}
          valor={desde}
          onCambiar={(v) => filtrar(conTramo(estado.filtros, m, [v, hasta]))}
        />
        <Extremo
          m={m}
          rotulo="Hasta"
          hoy={hoy}
          valor={hasta}
          onCambiar={(v) => filtrar(conTramo(estado.filtros, m, [desde, v]))}
        />
      </div>
      {sinImporte > 0 && (desde != null || hasta != null) && (
        <label className="text-tf-meta flex cursor-pointer items-center gap-2">
          <Checkbox
            checked={estado.filtros.conSinImporte}
            onCheckedChange={(si) => cambiar({ filtros: { ...estado.filtros, conSinImporte: si } })}
          />
          Incluir {cuantas(sinImporte, "que no publica", "que no publican")} importe
        </label>
      )}
    </div>
  );
}
