"use client";

import * as React from "react";
import { Segmented } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { cn, formatDate, formatNumber } from "@/lib/utils";
import {
  agrupar,
  CLASE_SELECT,
  queSeImporta,
  RESULTADOS,
  type FilaRevisada,
  type Grupo,
  type Resultado,
  type Revision,
} from "./historico";

/** Una lista de 2.000 filas no se lee de una vez, y pintarla entera se nota al desplegar cada lista. */
const TANDA = 50;

type Elegidos = ReadonlyMap<number, string>;

/** Las palabras de la columna del resultado que no se entienden, para decir qué significan. */
export function PalabrasDelResultado({
  palabras,
  resultados,
  onCambiar,
}: {
  palabras: Revision["sin_reconocer"];
  resultados: Readonly<Record<string, Resultado>>;
  onCambiar: (texto: string, resultado: Resultado | undefined) => void;
}) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className="space-y-3">
      <h3 id={id} className="text-tf-body font-semibold">
        ¿En qué quedaron estas ofertas?
      </h3>
      <ul className="space-y-3">
        {palabras.map(({ texto, filas }, i) => (
          <li key={texto} className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-2">
            <label htmlFor={`${id}-${i}`} className="text-tf-body min-w-0 break-words">
              {texto ? `«${texto}»` : "Sin resultado escrito"}{" "}
              <span className="text-muted-foreground tf-tnum">
                ({formatNumber(filas)} {filas === 1 ? "fila" : "filas"})
              </span>
            </label>
            <select
              id={`${id}-${i}`}
              value={resultados[texto] ?? ""}
              onChange={({ target }) => onCambiar(texto, RESULTADOS.find(({ valor }) => valor === target.value)?.valor)}
              className={CLASE_SELECT}
            >
              <option value="">No las importes</option>
              {RESULTADOS.map(({ valor, etiqueta }) => (
                <option key={valor} value={valor}>
                  {etiqueta}
                </option>
              ))}
            </select>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Dónde se ve ya lo importado, dónde tarda y dónde no cuenta. */
export function QueHaCambiado({ filas }: { filas: Revision["filas"] }) {
  const fases = new Set(filas.filter(({ situacion }) => situacion === "creada").map(({ status }) => status));
  if (fases.size === 0) return null;
  const cerradas = fases.has("won") || fases.has("lost") || fases.has("withdrawn");
  return (
    <ul className="text-tf-body max-w-prose list-disc space-y-1 pl-5">
      {cerradas ? <li>Las cerradas ya cuentan en Resultados y en Dirección, cada una en su fecha.</li> : null}
      {fases.has("won") ? (
        <>
          <li>Las ganadas aparecerán en Contratos en un día.</li>
          <li>Las ganadas con el contrato en vigor quedan a tu nombre, para avisarte antes de que se acabe.</li>
        </>
      ) : null}
      {fases.has("submitted") || fases.has("preparing") ? (
        <li>Las que siguen en curso están en el tablero, a tu nombre.</li>
      ) : null}
      <li>No cambian los pesos del Radar: para eso hace falta la nota que tenía cada oferta al abrirse.</li>
    </ul>
  );
}

function FilaDeLaLista({
  fila,
  escrito,
  elegido,
  onElegir,
}: {
  fila: FilaRevisada;
  escrito: string;
  elegido: string | undefined;
  onElegir?: (licitacionId: string | undefined) => void;
}) {
  const { expediente } = fila;
  const candidatos = fila.candidatos ?? [];
  const importado = queSeImporta(fila);
  const donde = fila.donde ?? `fila ${fila.n}`;
  return (
    <li className="border-divider flex gap-3 border-b py-3 last:border-0">
      <span
        className={cn(
          "text-tf-meta text-muted-foreground tf-tnum flex-none pt-0.5 break-words first-letter:uppercase",
          fila.donde ? "w-20" : "w-14",
        )}
      >
        {donde}
      </span>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-tf-body font-medium break-words">
          {expediente ? (expediente.titulo ?? expediente.expediente) : escrito || "Sin expediente ni enlace"}
        </p>
        {expediente ? (
          <p className="text-tf-meta text-muted-foreground break-words">
            {[expediente.expediente, expediente.organo].filter(Boolean).join(" · ")}
          </p>
        ) : null}
        {importado ? <p className="text-tf-meta tf-tnum">{importado}</p> : null}
        {fila.nota ? <p className="text-tf-meta text-muted-foreground">{fila.nota}</p> : null}
        {/* Con uno solo se ve sin desplegar la lista: «Dar por buenas» lo acepta de una vez. */}
        {candidatos.length === 1 ? (
          <p className="text-tf-meta break-words">
            El único es de {candidatos[0].organo ?? "un órgano sin nombre"}
            {candidatos[0].titulo ? `: ${candidatos[0].titulo}` : ""}
          </p>
        ) : null}
        {onElegir && fila.situacion === "elegir" ? (
          <select
            aria-label={`Expediente de la ${donde}`}
            value={elegido ?? ""}
            onChange={({ target }) => onElegir(target.value || undefined)}
            className={CLASE_SELECT}
          >
            <option value="">Elige cuál es, o déjala sin importar</option>
            {candidatos.map((candidato) => (
              <option key={candidato.licitacion_id} value={candidato.licitacion_id}>
                {[
                  candidato.organo,
                  candidato.expediente,
                  candidato.fecha_publicacion ? formatDate(candidato.fecha_publicacion) : null,
                  candidato.titulo,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </option>
            ))}
          </select>
        ) : null}
        {onElegir && elegido && fila.situacion !== "elegir" ? (
          <Button type="button" variant="link" size="xs" className="px-0" onClick={() => onElegir(undefined)}>
            Elegir otro expediente
          </Button>
        ) : null}
      </div>
    </li>
  );
}

/**
 * Qué pasa con cada fila, repartidas por lo que les toca. Sin `onElegir` ya está
 * importado y solo se lee.
 */
export function FilasPorGrupo({
  revision,
  escrito,
  elegidos,
  onElegir,
}: {
  revision: Revision;
  /** Lo que la hoja dice de cada fila, para reconocer las que no casan con nada. */
  escrito: ReadonlyMap<number, string>;
  elegidos: Elegidos;
  onElegir?: (cambios: ReadonlyArray<readonly [number, string | undefined]>) => void;
}) {
  const grupos = agrupar(revision);
  const [visto, setVisto] = React.useState<Grupo>("elegir");
  const [tope, setTope] = React.useState(TANDA);
  const actual = grupos.find(({ grupo }) => grupo === visto) ?? grupos[0];
  if (!actual) return null;
  const deUna =
    onElegir && actual.grupo === "elegir"
      ? actual.filas.filter((fila) => fila.candidatos?.length === 1 && !elegidos.has(fila.n))
      : [];
  return (
    <div className="space-y-2">
      <Segmented
        aria-label="Qué pasa con las filas"
        value={actual.grupo}
        onChange={(grupo) => {
          setVisto(grupo);
          setTope(TANDA);
        }}
        options={grupos.map(({ grupo, rotulo, filas }) => ({
          value: grupo,
          label: rotulo,
          count: formatNumber(filas.length),
        }))}
      />
      {onElegir && deUna.length > 1 ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-auto py-1.5 text-left whitespace-normal"
          onClick={() => onElegir(deUna.map((fila) => [fila.n, fila.candidatos?.[0]?.licitacion_id] as const))}
        >
          Dar por buenas las {formatNumber(deUna.length)} que solo tienen una opción
        </Button>
      ) : null}
      <ul aria-label={actual.rotulo}>
        {actual.filas.slice(0, tope).map((fila) => (
          <FilaDeLaLista
            key={fila.n}
            fila={fila}
            escrito={escrito.get(fila.n) ?? ""}
            elegido={elegidos.get(fila.n)}
            onElegir={onElegir ? (licitacionId) => onElegir([[fila.n, licitacionId]]) : undefined}
          />
        ))}
      </ul>
      {actual.filas.length > tope ? (
        <Button type="button" variant="outline" size="sm" onClick={() => setTope(tope + TANDA)}>
          Ver más ({formatNumber(actual.filas.length - tope)})
        </Button>
      ) : null}
    </div>
  );
}
