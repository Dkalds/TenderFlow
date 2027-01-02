"use client";

/**
 * F1.6 — etiquetas de organización sobre un favorito, una oportunidad o una
 * cuenta: el selector para ponerlas y quitarlas. Los chips que solo las
 * enseñan están en `etiqueta-chips.tsx`.
 */
import * as React from "react";
import { Plus } from "lucide-react";
import { EtiquetaChip } from "@/components/etiquetas/etiqueta-chips";
import { BotonEtiquetas } from "@/components/etiquetas/etiquetas-diferidas";
import { Button } from "@/components/ui/button";
import { type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";
import { Checkbox } from "@/components/ui/checkbox";
import { ETIQUETA_CAMPO } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import {
  COLORES_ETIQUETA,
  MAX_ETIQUETAS,
  type EtiquetaAplicada,
  type ObjetoEtiquetable,
  useCambiarEtiqueta,
  useCrearEtiqueta,
  useEtiquetas,
} from "@/hooks/use-etiquetas";
import { cn } from "@/lib/utils";

export interface EtiquetasEditorProps {
  objetoTipo: ObjetoEtiquetable;
  objetoId: string;
  aplicadas: readonly EtiquetaAplicada[] | undefined;
  /** Qué se etiqueta, para el nombre accesible del botón. */
  descripcion: string;
  /** Bajo una columna que ya se llama «Etiquetas». */
  soloIcono?: boolean;
}

/**
 * Selector de etiquetas de **un** objeto. `aplicadas` viene del llamante
 * (normalmente de `useEtiquetasDe` para toda la lista), así que abrirlo no
 * cuesta una petición por fila.
 */
export function EtiquetasEditor({
  objetoTipo,
  objetoId,
  aplicadas,
  descripcion,
  soloIcono,
  ...montaje
}: EtiquetasEditorProps & MontajeDiferido) {
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const [abierto, setAbierto] = React.useState(abiertoAlMontar);
  const [nombre, setNombre] = React.useState("");
  const [color, setColor] = React.useState<string>(COLORES_ETIQUETA[0]);
  const etiquetas = useEtiquetas();
  const cambiar = useCambiarEtiqueta();
  const crear = useCrearEtiqueta();
  const idsAplicadas = new Set((aplicadas ?? []).map((e) => e.id));
  const todas = etiquetas.data ?? [];
  const llena = todas.length >= MAX_ETIQUETAS;
  const baseId = `etiquetas-${objetoTipo}-${objetoId}`;

  const alternar = (etiquetaId: number, aplicar: boolean) =>
    cambiar.mutate({ etiquetaId, objetoTipo, objetoId, aplicar });

  const crearYAplicar = async (event: React.FormEvent) => {
    event.preventDefault();
    const limpio = nombre.trim();
    if (!limpio) return;
    try {
      const etiqueta = await crear.mutateAsync({ nombre: limpio, color });
      setNombre("");
      alternar(etiqueta.id, true);
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  return (
    <Popover open={abierto} onOpenChange={setAbierto}>
      <PopoverTrigger asChild>
        <BotonEtiquetas ref={disparador} descripcion={descripcion} soloIcono={soloIcono} />
      </PopoverTrigger>
      <PopoverContent aria-label="Etiquetas" align="end" className="w-72 p-3">
        <fieldset>
          <legend className="text-tf-meta mb-2 font-semibold">Etiquetas del equipo</legend>
          {etiquetas.isPending ? (
            // Filas con la forma de las de verdad (casilla + chip) para que el
            // popover no cambie de alto al llegar la lista.
            <div role="status" aria-label="Cargando etiquetas" className="space-y-1">
              {["w-24", "w-32", "w-20"].map((ancho) => (
                <div key={ancho} aria-hidden="true" className="flex items-center gap-2">
                  <Skeleton className="size-4 rounded-sm" />
                  <Skeleton className={cn("h-5", ancho)} />
                </div>
              ))}
            </div>
          ) : todas.length === 0 ? (
            <p className="text-tf-meta text-muted-foreground">
              Tu organización aún no tiene etiquetas. Crea la primera abajo.
            </p>
          ) : (
            <ul className="max-h-56 space-y-1 overflow-y-auto">
              {todas.map((etiqueta) => {
                const id = `${baseId}-${etiqueta.id}`;
                return (
                  <li key={etiqueta.id} className="flex items-center gap-2">
                    <Checkbox
                      id={id}
                      checked={idsAplicadas.has(etiqueta.id)}
                      disabled={cambiar.isPending}
                      onCheckedChange={(value) => alternar(etiqueta.id, value === true)}
                    />
                    <label htmlFor={id} className="min-w-0 flex-1 cursor-pointer">
                      <EtiquetaChip etiqueta={etiqueta} />
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </fieldset>

        <form onSubmit={crearYAplicar} className="border-divider mt-3 space-y-2 border-t pt-3">
          <label htmlFor={`${baseId}-nueva`} className={ETIQUETA_CAMPO}>
            Nueva etiqueta
          </label>
          <div className="flex gap-1.5">
            <Input
              id={`${baseId}-nueva`}
              value={nombre}
              maxLength={40}
              disabled={llena}
              onChange={(event) => setNombre(event.target.value)}
              placeholder="p. ej. Q4, prioridad…"
              className="text-tf-meta h-8"
            />
            <Button type="submit" size="sm" className="h-8" disabled={llena || !nombre.trim() || crear.isPending}>
              <Plus aria-hidden="true" />
              <span className="sr-only">Crear y aplicar</span>
            </Button>
          </div>
          <div role="radiogroup" aria-label="Color" className="flex gap-1.5">
            {COLORES_ETIQUETA.map((opcion) => (
              <button
                key={opcion}
                type="button"
                role="radio"
                aria-checked={color === opcion}
                aria-label={`Color ${opcion}`}
                onClick={() => setColor(opcion)}
                className={cn(
                  "h-5 w-5 rounded-full border-2",
                  color === opcion ? "border-foreground" : "border-transparent",
                )}
              >
                <svg aria-hidden="true" viewBox="0 0 16 16" className="h-full w-full">
                  <circle cx="8" cy="8" r="8" fill={opcion} />
                </svg>
              </button>
            ))}
          </div>
          {llena ? (
            <p className="text-tf-micro text-muted-foreground">
              Tu organización tiene {MAX_ETIQUETAS} etiquetas, el máximo. Borra alguna para crear otra.
            </p>
          ) : null}
        </form>
      </PopoverContent>
    </Popover>
  );
}
