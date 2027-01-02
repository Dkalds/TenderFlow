"use client";

import { useState } from "react";
import { Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useDeleteView, useSavedViews, useSaveView } from "@/lib/saved-views";
import { formatNumber } from "@/lib/utils";
import { consultaDe, estadoDeVista, vistaDeEstado } from "../../_lib/en-plazo/estado";
import type { Mesa } from "../../_hooks/use-mesa";
import { useVistasRapidas } from "../../_hooks/use-vistas-rapidas";
import { FileteMenu, OpcionMenu } from "./menu-columna";

/**
 * Las vistas con nombre: guardan los filtros, el orden, el grupo y las columnas. Guardar
 * con un nombre que ya existe la actualiza. Son las mismas vistas del resto de la consola:
 * las de antes, que solo traían el ámbito, se abren igual.
 */
export function MenuVistas({ mesa }: { mesa: Mesa }) {
  const { estado, comunidadDe, cambiar, filtrar, cerrar } = mesa;
  const rapidas = useVistasRapidas(mesa);
  const { data: guardadas = [], isLoading } = useSavedViews();
  const guardar = useSaveView();
  const eliminar = useDeleteView();
  const [nombre, setNombre] = useState("");
  const limpio = nombre.trim();
  const yaExiste = guardadas.some((v) => v.name === limpio);
  const ahora = consultaDe(estado);
  // Una vista de una versión que no se entiende no se ofrece: abrirla no haría nada.
  const vistas = guardadas.flatMap((vista) => {
    const suya = estadoDeVista(vista.filters_json);
    return suya ? [{ vista, suya, puesta: consultaDe(suya) === ahora }] : [];
  });

  return (
    <div>
      <h2 className="text-tf-body px-2 pb-1 font-semibold">Vistas rápidas</h2>
      {rapidas.map(({ nombre: rapida, puesta, deja, n }) => (
        <OpcionMenu
          key={rapida}
          puesta={puesta}
          detalle={n != null && <span className="tf-tnum text-tf-meta text-muted-foreground">{formatNumber(n)}</span>}
          onClick={() => {
            cerrar();
            filtrar(deja);
          }}
        >
          {rapida}
        </OpcionMenu>
      ))}
      <FileteMenu />
      <h2 className="text-tf-body px-2 pb-2 font-semibold">Vistas guardadas</h2>
      <form
        className="flex items-center gap-1.5 px-1"
        onSubmit={(event) => {
          event.preventDefault();
          if (limpio) {
            guardar.mutate(
              { name: limpio, filters_json: vistaDeEstado(estado, comunidadDe) },
              { onSuccess: () => setNombre("") },
            );
          }
        }}
      >
        <Input
          value={nombre}
          maxLength={80}
          onChange={(event) => setNombre(event.target.value)}
          placeholder="Nombre para lo que ves ahora"
          aria-label="Nombre de la vista"
          className="h-8 px-2"
        />
        <Button type="submit" size="sm" disabled={!limpio || guardar.isPending}>
          {yaExiste ? "Actualizar" : "Guardar"}
        </Button>
      </form>
      <FileteMenu />
      {vistas.length === 0 && (
        <p className="text-tf-meta text-muted-foreground px-2 py-1">
          {isLoading ? "Cargando…" : "Aún no has guardado ninguna."}
        </p>
      )}
      <ul>
        {vistas.map(({ vista, suya, puesta }) => (
          <li key={vista.id} className="flex items-center gap-1">
            <OpcionMenu
              puesta={puesta}
              onClick={() => {
                cerrar();
                cambiar(suya);
              }}
            >
              {vista.name}
            </OpcionMenu>
            <Button
              variant="ghost"
              size="icon-sm"
              className="text-muted-foreground"
              aria-label={`Eliminar la vista ${vista.name}`}
              disabled={eliminar.isPending}
              onClick={() => eliminar.mutate(vista)}
            >
              <Trash2 aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
