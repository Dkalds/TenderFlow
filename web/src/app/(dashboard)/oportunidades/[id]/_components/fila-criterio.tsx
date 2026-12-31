"use client";

import * as React from "react";
import { ChevronRight, Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { usePuntuarCriterio, type CriterioPuntuado } from "@/hooks/use-pursuit-go-no-go";
import { cn } from "@/lib/utils";
import { NOMBRE_VISTA, type Vista } from "../_lib/vistas";
import { useFicha } from "./ficha-contexto";

const ESCALA = [1, 2, 3, 4, 5] as const;

/** Dónde se comprueba cada criterio. Uno que la organización añada no lleva enlace. */
const VISTA_DE_CRITERIO = new Map<string, Vista>([
  ["encaje", "expediente"],
  ["capacidad", "encaje"],
  ["competencia", "precio"],
  ["rentabilidad", "precio"],
  ["riesgo", "expediente"],
]);

/** Cinco tramos: el que se pulsa queda puesto, sin pasar por «Guardar». */
function Puntuacion({
  criterio,
  valor,
  onPuntuar,
}: {
  criterio: CriterioPuntuado;
  valor: number | null | undefined;
  onPuntuar?: (valor: number) => void;
}) {
  const tramo = (n: number) => (
    <span
      className={cn("block h-3.5 w-full rounded-sm", valor != null && n <= valor ? "bg-primary" : "bg-secondary")}
    />
  );
  if (!onPuntuar) {
    return (
      <span
        role="img"
        aria-label={valor == null ? "Sin puntuar" : `${valor} de 5`}
        className="flex w-43 flex-none items-center gap-1"
      >
        {ESCALA.map((n) => (
          <React.Fragment key={n}>{tramo(n)}</React.Fragment>
        ))}
      </span>
    );
  }
  return (
    <span role="group" aria-label={`Puntuación de «${criterio.etiqueta}»`} className="-mx-0.5 flex w-44 flex-none">
      {ESCALA.map((n) => (
        <button
          key={n}
          type="button"
          aria-label={`${n} de 5`}
          aria-pressed={valor === n}
          onClick={() => valor !== n && onPuntuar(n)}
          className="tf-pressable hover:bg-accent flex h-11 flex-1 items-center rounded-sm px-0.5 md:h-8"
        >
          {tramo(n)}
        </button>
      ))}
    </span>
  );
}

/** Un criterio del Go/No-Go: cuánto se le ha dado, por qué y qué se sabe de él. */
export function FilaCriterio({
  criterio,
  pursuitId,
  dato,
  editable,
}: {
  criterio: CriterioPuntuado;
  pursuitId: number;
  dato?: string;
  editable: boolean;
}) {
  const { irA } = useFicha();
  const puntuar = usePuntuarCriterio(pursuitId);
  const [editando, setEditando] = React.useState(false);
  const lapiz = React.useRef<HTMLButtonElement>(null);
  // Lo que va en vuelo manda: puntuar otra vez no puede devolver el motivo de antes.
  const { puntuacion, motivo } = puntuar.isPending ? puntuar.variables : criterio;
  const vista = VISTA_DE_CRITERIO.get(criterio.criterio);

  const cerrar = () => {
    setEditando(false);
    requestAnimationFrame(() => lapiz.current?.focus());
  };
  const anotar = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (puntuacion == null) return;
    const escrito = String(new FormData(event.currentTarget).get("motivo") ?? "").trim();
    puntuar.mutate({ criterio: criterio.criterio, puntuacion, motivo: escrito || null }, { onSuccess: cerrar });
  };

  return (
    <li className="border-divider-subtle flex min-h-15 flex-wrap items-center gap-x-5 gap-y-1 border-t py-2 pr-2 pl-4 md:flex-nowrap md:pl-5">
      <h3 className="text-tf-body flex-1 font-semibold md:w-32 md:flex-none">{criterio.etiqueta}</h3>
      <Puntuacion
        criterio={criterio}
        valor={puntuacion}
        onPuntuar={
          editable
            ? (valor) =>
                puntuar.mutate({ criterio: criterio.criterio, puntuacion: valor, motivo: motivo?.trim() || null })
            : undefined
        }
      />
      <div className="text-tf-body flex min-w-0 flex-1 basis-full items-center gap-1 md:basis-0">
        {editando ? (
          <form onSubmit={anotar} className="flex min-w-0 flex-1 items-center gap-1">
            <Input
              // eslint-disable-next-line jsx-a11y/no-autofocus -- lo abre el lápiz de esta fila: el foco sigue a lo que se acaba de pulsar
              autoFocus
              name="motivo"
              aria-label={`Motivo de «${criterio.etiqueta}»`}
              defaultValue={motivo ?? ""}
              maxLength={1000}
              placeholder="Por qué esta puntuación"
              onKeyDown={(event) => event.key === "Escape" && cerrar()}
              className="min-w-0 flex-1"
            />
            <Button type="submit" size="sm" disabled={puntuar.isPending}>
              Guardar
            </Button>
          </form>
        ) : (
          <>
            <div className="min-w-0 flex-1 wrap-anywhere">
              {motivo ? <p>{motivo}</p> : null}
              {dato || !motivo ? (
                <p className={cn(motivo && "text-tf-meta", "text-muted-foreground")}>
                  {dato ?? (puntuacion == null ? "Sin puntuar." : "Sin motivo anotado.")}
                </p>
              ) : null}
            </div>
            {editable && puntuacion != null ? (
              <Button
                ref={lapiz}
                type="button"
                variant="ghost"
                size="icon-sm"
                className="diana-tactil text-muted-foreground flex-none"
                aria-label={`${motivo ? "Cambiar" : "Anotar"} el motivo de «${criterio.etiqueta}»`}
                onClick={() => setEditando(true)}
              >
                <Pencil aria-hidden="true" />
              </Button>
            ) : null}
            {vista ? (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="diana-tactil text-muted-foreground flex-none"
                aria-label={`«${criterio.etiqueta}» en ${NOMBRE_VISTA[vista]}`}
                onClick={() => irA(vista)}
              >
                <ChevronRight aria-hidden="true" />
              </Button>
            ) : null}
          </>
        )}
      </div>
    </li>
  );
}
