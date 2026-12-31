"use client";

import * as React from "react";
import { Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { usePapelNuevo } from "../../_hooks/use-papel-nuevo";
import type { Alcance } from "../../_lib/alcance";
import { type Certificacion, hastaCuando } from "../../_lib/papeles";
import { filaDocumento } from "./capacidad-documento";

/** Donde se suelta el PDF, lo que hemos leído de él y lo que se enciende al guardarlo. */
export function SoltarPapel({
  nuevo,
  alcance,
  selector,
  renueva,
  onElegir,
}: {
  nuevo: ReturnType<typeof usePapelNuevo>;
  alcance?: Alcance;
  selector: React.RefObject<HTMLInputElement | null>;
  renueva?: Certificacion;
  onElegir: () => void;
}) {
  const [encima, setEncima] = React.useState(false);
  const { leido, guardado } = nuevo;
  const ventanas = alcance && guardado?.cumplia !== undefined ? alcance.cumple - guardado.cumplia : 0;
  return (
    <div className="space-y-3">
      <input
        ref={selector}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        aria-label="PDF del papel"
        onChange={({ target }) => {
          const fichero = target.files?.[0];
          // Se vacía siempre: volver a elegir el mismo tiene que disparar `change`.
          target.value = "";
          if (fichero) void nuevo.soltar(fichero, renueva);
        }}
      />
      {nuevo.leyendo ? (
        <div role="status" className="flex min-h-16 items-center gap-4 rounded-xl">
          <Skeleton className="h-16 w-full rounded-xl" />
          <span className="sr-only">Leyendo el PDF</span>
        </div>
      ) : leido ? (
        <form
          aria-label="Lo que hemos leído"
          className="bg-accent text-accent-foreground text-tf-body space-y-3 rounded-xl p-4"
          onSubmit={(evento) => {
            evento.preventDefault();
            void nuevo.guardar(alcance?.cumple);
          }}
        >
          {leido.aMano ? (
            <>
              {leido.aviso ? <p className="font-medium text-pretty">{leido.aviso}</p> : null}
              <div className="text-foreground flex flex-wrap items-end gap-2">
                {filaDocumento(leido.papel, nuevo.corregir)}
              </div>
            </>
          ) : (
            <p className="text-tf-lede font-medium text-pretty" role="status">
              {leido.papel.nombre}, {hastaCuando({ estado: "vigente", vigente_hasta: leido.papel.vigente_hasta })}.
              ¿Está bien?
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={nuevo.guardando || !leido.papel.nombre.trim()}>
              {nuevo.guardando ? "Guardando…" : leido.aMano ? "Guardar" : "Sí, guardar"}
            </Button>
            {leido.aMano ? null : (
              <Button type="button" variant="outline" onClick={() => nuevo.corregir({})}>
                Corregir
              </Button>
            )}
            <Button type="button" variant="ghost" disabled={nuevo.guardando} onClick={nuevo.descartar}>
              Descartar
            </Button>
          </div>
        </form>
      ) : (
        <button
          type="button"
          onClick={() => onElegir()}
          onDragOver={(evento) => {
            evento.preventDefault();
            setEncima(true);
          }}
          onDragLeave={() => setEncima(false)}
          onDrop={(evento) => {
            evento.preventDefault();
            setEncima(false);
            const fichero = evento.dataTransfer.files[0];
            if (fichero) void nuevo.soltar(fichero);
          }}
          className={cn(
            "text-tf-body flex min-h-16 w-full cursor-pointer items-center justify-center gap-3 rounded-xl border-2 border-dashed px-4 py-3 text-left transition-colors",
            encima ? "border-primary bg-accent" : "border-input hover:border-primary",
          )}
        >
          <Upload className="size-5 flex-none" aria-hidden="true" />
          <span className="text-pretty">
            <span className="font-semibold">Suelta aquí un PDF.</span> Leemos qué es y hasta cuándo vale.
          </span>
        </button>
      )}
      <div role="status">
        {nuevo.rechazo ? <p className="text-tf-body text-destructive font-medium">{nuevo.rechazo}</p> : null}
        {guardado ? (
          <p className="text-tf-body font-medium text-pretty">
            {guardado.nombre}: guardado.{" "}
            {ventanas > 0
              ? `Arriba ${ventanas === 1 ? "se ha encendido una ventana más" : `se han encendido ${ventanas} ventanas más`}.`
              : "Te avisaremos 60, 30 y 7 días antes de que caduque."}
          </p>
        ) : null}
      </div>
    </div>
  );
}
