"use client";

import * as React from "react";
import { Download, Upload } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { cn, formatTamano } from "@/lib/utils";
import { MAX_BYTES_HOJA, PLANTILLA } from "./historico";

/** Dónde se suelta la hoja, qué se espera de ella y la plantilla para quien empieza de cero. */
export function ElegirFichero({ leyendo, onFichero }: { leyendo: boolean; onFichero: (fichero: File) => void }) {
  const selector = React.useRef<HTMLInputElement>(null);
  const [encima, setEncima] = React.useState(false);
  const [rechazo, setRechazo] = React.useState<string | null>(null);

  const soltar = (fichero: File | undefined) => {
    if (!fichero || leyendo) return;
    const grande = fichero.size > MAX_BYTES_HOJA;
    setRechazo(
      grande
        ? `Pesa ${formatTamano(fichero.size)} y el tope son ${formatTamano(MAX_BYTES_HOJA)}. Pártela en dos.`
        : null,
    );
    if (!grande) onFichero(fichero);
  };

  return (
    <div className="space-y-4">
      <input
        ref={selector}
        type="file"
        accept=".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        className="hidden"
        aria-label="Hoja con las ofertas"
        onChange={({ target }) => {
          const fichero = target.files?.[0];
          // Se vacía siempre: volver a elegir la misma, ya corregida, tiene que disparar `change`.
          target.value = "";
          soltar(fichero);
        }}
      />
      <button
        type="button"
        aria-disabled={leyendo || undefined}
        onClick={() => (leyendo ? undefined : selector.current?.click())}
        onDragOver={(evento) => {
          evento.preventDefault();
          setEncima(true);
        }}
        onDragLeave={() => setEncima(false)}
        onDrop={(evento) => {
          evento.preventDefault();
          setEncima(false);
          soltar(evento.dataTransfer.files[0]);
        }}
        className={cn(
          "text-tf-body flex min-h-24 w-full cursor-pointer items-center justify-center gap-3 rounded-xl border-2 border-dashed px-4 py-3 text-left transition-colors aria-disabled:cursor-default",
          encima ? "border-primary bg-accent" : "border-input hover:border-primary",
        )}
      >
        <Upload className="size-5 flex-none" aria-hidden="true" />
        <span className="text-pretty">
          {leyendo ? (
            "Leyendo la hoja…"
          ) : (
            <>
              <span className="font-semibold">Suelta aquí la hoja o elígela.</span> Excel (.xlsx) o CSV, hasta 2.000
              filas.
            </>
          )}
        </span>
      </button>
      {/* Fuera del botón: un `status` dentro le quitaría el nombre. */}
      <p role="status" className="sr-only">
        {leyendo ? "Leyendo la hoja…" : ""}
      </p>
      {rechazo ? (
        <p role="alert" className="text-tf-body text-destructive">
          {rechazo}
        </p>
      ) : null}
      <div className="text-tf-body text-muted-foreground max-w-prose space-y-2">
        <p>
          Cada oferta se busca por su enlace, o por el número de expediente y el órgano. Las columnas pueden llamarse
          como quieras: después dices cuál es cada una.
        </p>
        <p>Solo entran las licitaciones publicadas que están en Outvey. De las demás te damos la lista.</p>
      </div>
      <a href={PLANTILLA} download className={buttonVariants({ variant: "outline", size: "sm" })}>
        <Download aria-hidden="true" />
        Descargar plantilla
      </a>
    </div>
  );
}
