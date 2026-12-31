"use client";

import * as React from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { cn, formatCompactCurrency, formatCurrency, formatDia, formatNumber } from "@/lib/utils";
import { type Concurso, type EstadoVentana, estadoCon, faltasDe } from "../../_lib/alcance";
import { ENLACE } from "../personas/ficha-persona";

const cierraEl = (dia: string) => `cierra el ${formatDia(dia, { day: "numeric", month: "long" })}`;

/** Un concurso, el de la ventana elegida. */
export function DetalleConcurso({ concurso, estado }: { concurso: Concurso; estado: EstadoVentana }) {
  const datos = [
    concurso.importe == null ? null : formatCurrency(concurso.importe),
    concurso.fecha_limite ? cierraEl(concurso.fecha_limite) : null,
  ].filter(Boolean);
  return (
    <div className="text-tf-body space-y-2">
      <div>
        <h3 className="font-display text-tf-lede font-semibold text-balance">
          {concurso.organo ?? "Órgano sin publicar"}
        </h3>
        <p className="text-muted-foreground text-pretty">{concurso.titulo}</p>
        {datos.length ? <p className="text-muted-foreground tf-tnum">{datos.join(" · ")}</p> : null}
      </div>
      <QueTeFrena concurso={concurso} estado={estado} />
    </div>
  );
}

/** Qué falta para presentarse, lo que queda por comprobar y el camino a la ficha. */
function QueTeFrena({ concurso, estado }: { concurso: Concurso; estado: EstadoVentana }) {
  const { faltan = [], por_comprobar: porComprobar } = concurso;
  return (
    <>
      {estado === "sin_leer" ? (
        <p className="font-medium">Aún no sabemos qué pide su pliego.</p>
      ) : estado === "cumple" ? (
        <p className="text-success font-medium">
          {porComprobar ? "Nada de lo que hemos comprobado te frena." : "Cumples lo que pide."}
        </p>
      ) : estado === "por_comprobar" ? (
        <p className="font-medium">No hemos podido comprobar lo que pide.</p>
      ) : (
        <>
          <p className="font-semibold">
            {estado === "encendida" ? "Con lo que has marcado, te presentas. Hoy te falta: " : "Te falta: "}
            {faltan.map(({ requisito }) => requisito).join(", ")}.
          </p>
          <ul className="text-muted-foreground space-y-1">
            {faltan.map(({ requisito, motivo }) => (
              <li key={requisito} className="text-pretty">
                {motivo}
              </li>
            ))}
          </ul>
        </>
      )}
      {porComprobar ? (
        <p className="text-muted-foreground">
          {porComprobar === 1 ? "Queda 1 requisito" : `Quedan ${porComprobar} requisitos`} por comprobar en el pliego.
        </p>
      ) : null}
      <EnlaceFicha idExterno={concurso.id_externo} className={cn(ENLACE, "diana-tactil inline-block")}>
        Abrir la ficha
      </EnlaceFicha>
    </>
  );
}

const EN_LISTA: Record<EstadoVentana, { texto: string; tono: string }> = {
  cumple: { texto: "Puedes presentarte", tono: "text-success" },
  encendida: { texto: "Se encendería", tono: "text-warning" },
  falta: { texto: "Te falta algo", tono: "text-muted-foreground" },
  por_comprobar: { texto: "Por comprobar", tono: "text-muted-foreground" },
  sin_leer: { texto: "Sin requisitos leídos", tono: "text-muted-foreground" },
};

/** Una tecnología entera y, si se piden, sus concursos uno a uno: es lo que se usa en estrecho y con teclado. */
export function DetalleTecnologia({
  nombre,
  cumple,
  concursos,
  marcadas,
}: {
  nombre: string;
  cumple: number;
  concursos: readonly Concurso[];
  marcadas: ReadonlySet<string>;
}) {
  const [abierta, setAbierta] = React.useState(false);
  const faltas = faltasDe(concursos);
  const con = (cual: Concurso["estado"]) => concursos.filter(({ estado }) => estado === cual).length;
  const sinLeer = con("sin_leer");
  const porComprobar = con("por_comprobar");
  const pendientes = [
    sinLeer ? `${sinLeer === 1 ? "1 pliego" : `${sinLeer} pliegos`} sin requisitos leídos` : null,
    porComprobar ? `${porComprobar} por comprobar` : null,
  ].filter(Boolean);
  return (
    <div className="text-tf-body space-y-2">
      <div>
        <h3 className="font-display text-tf-lede font-semibold">{nombre}</h3>
        <p className="text-muted-foreground tf-tnum">
          {!concursos.length
            ? "Ahora no hay concursos abiertos. Su edificio crecerá con el primero."
            : cumple
              ? `Puedes presentarte a ${formatNumber(cumple)} de ${formatNumber(concursos.length)}`
              : concursos.length === 1
                ? "1 concurso abierto"
                : `${formatNumber(concursos.length)} concursos abiertos`}
        </p>
      </div>
      {faltas.length || pendientes.length ? (
        <p className="font-medium text-pretty">
          {faltas.length
            ? `Te falta: ${faltas
                .slice(0, 3)
                .map((falta) => `${falta.requisito} (${falta.concursos})`)
                .join(", ")}. `
            : null}
          {pendientes.length ? `${pendientes.join(" y ")}.` : null}
        </p>
      ) : null}
      {concursos.length ? (
        <button
          type="button"
          aria-expanded={abierta}
          onClick={() => setAbierta(!abierta)}
          className={cn(ENLACE, "diana-tactil cursor-pointer")}
        >
          {abierta
            ? "Ocultar los concursos"
            : concursos.length === 1
              ? "Ver el concurso"
              : `Ver los ${concursos.length} concursos`}
        </button>
      ) : null}
      {abierta ? <Lista nombre={nombre} concursos={concursos} marcadas={marcadas} /> : null}
    </div>
  );
}

function Lista({
  nombre,
  concursos,
  marcadas,
}: {
  nombre: string;
  concursos: readonly Concurso[];
  marcadas: ReadonlySet<string>;
}) {
  const [abierto, setAbierto] = React.useState<string | null>(null);
  return (
    <ul className="divide-divider max-h-96 divide-y overflow-y-auto" aria-label={`Concursos de ${nombre}`}>
      {concursos.map((concurso) => {
        const estado = estadoCon(concurso, marcadas);
        const { texto, tono } = EN_LISTA[estado];
        const este = concurso.id_externo === abierto;
        return (
          <li key={concurso.id_externo}>
            <button
              type="button"
              aria-expanded={este}
              onClick={() => setAbierto(este ? null : concurso.id_externo)}
              className="group flex min-h-12 w-full cursor-pointer items-baseline gap-3 py-2 text-left"
            >
              <span className="min-w-0 flex-1">
                <span className={cn("group-hover:underline", este ? "font-medium" : "line-clamp-2")}>
                  {concurso.titulo}
                </span>{" "}
                <span className="text-tf-meta text-muted-foreground tf-tnum block">
                  {concurso.importe == null ? "Sin importe" : formatCompactCurrency(concurso.importe)}
                  {concurso.fecha_limite ? `, ${cierraEl(concurso.fecha_limite)}` : null}
                </span>
              </span>{" "}
              <span className={cn("text-tf-meta flex-none font-medium", tono)}>{texto}</span>
            </button>
            {este ? (
              <div className="space-y-2 pb-4">
                <QueTeFrena concurso={concurso} estado={estado} />
              </div>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
