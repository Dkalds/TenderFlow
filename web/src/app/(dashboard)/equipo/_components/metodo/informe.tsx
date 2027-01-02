"use client";

import { PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { DIAS, type GuardarProgramacion, useVistaPreviaInforme } from "@/hooks/use-report-schedule";
import { cn, formatCurrency, formatDateTime, formatHoraMinuto, formatNumber, formatPartesDia } from "@/lib/utils";
import type { Metodo } from "../../_hooks/use-metodo";
import { aHorarioLocal, aHorarioUtc, horarioLocalDisponible, proximaEntrega } from "../../_lib/horario-informe";
import { contarAnio, contarInforme, explicarEstado } from "../../_lib/metodo";
import { MasMenos } from "./mas-menos";
import { ParaQuien } from "./para-quien";

/** Como se rotulan los días en un calendario: el miércoles es la X. */
const LETRAS = "LMXJVSD";
const TITULO = "font-semibold";
const hora = (h: number) => `${String(h).padStart(2, "0")}:00`;

/** El resumen de la semana por correo: qué día sale, para quién y qué contaría hoy. */
export function Informe({ metodo }: { metodo: Metodo }) {
  const programacion = metodo.resumen.valor;
  if (!programacion) return <Skeleton className="h-96 w-full" />;
  return (
    <div className="grid gap-x-16 gap-y-10 xl:grid-cols-2">
      <Envio metodo={metodo} programacion={programacion} />
      <Previa metodo={metodo} programacion={programacion} />
    </div>
  );
}

function Envio({ metodo, programacion }: { metodo: Metodo; programacion: GuardarProgramacion }) {
  const { activo, dia_semana: diaUtc, hora_utc: horaUtc } = programacion;
  const cambiar = (cambio: Partial<GuardarProgramacion>) => metodo.resumen.cambiar({ ...programacion, ...cambio });
  // Se elige en el horario de quien mira y se guarda en UTC; donde la hora local no cae
  // en una hora UTC entera, se elige en UTC y se dice.
  const enLocal = horarioLocalDisponible();
  const elegido = enLocal ? aHorarioLocal(diaUtc, horaUtc) : { dia: diaUtc, hora: horaUtc };
  const programar = (dia: number, h: number) =>
    cambiar(enLocal ? aHorarioUtc(dia, h) : { dia_semana: dia, hora_utc: h });
  return (
    <section aria-labelledby="metodo-informe" className="min-w-0 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id="metodo-informe" className="font-display text-tf-title font-semibold">
          Un resumen a la semana
        </h3>
        <label className="text-tf-body flex min-h-11 cursor-pointer items-center gap-3 md:min-h-9">
          {activo ? "Encendido" : "Apagado"}
          <Switch
            checked={activo}
            onCheckedChange={(nuevo) => cambiar({ activo: nuevo })}
            aria-label="Enviar el resumen"
          />
        </label>
      </div>
      <div className="space-y-2">
        <p className={TITULO}>Qué día</p>
        <div role="group" aria-label="Día del envío" className="flex max-w-lg gap-1.5">
          {DIAS.map((dia, i) => (
            <button
              key={dia}
              type="button"
              aria-pressed={i === elegido.dia}
              aria-label={dia}
              // La abreviatura es dibujo: el nombre del botón es el día entero.
              data-letra={LETRAS[i]}
              data-corto={dia.slice(0, 3)}
              onClick={() => programar(i, elegido.hora)}
              className={cn(
                "text-tf-body h-11 min-w-0 flex-1 cursor-pointer rounded-md border capitalize transition-colors before:content-[attr(data-letra)] md:before:content-[attr(data-corto)]",
                i === elegido.dia
                  ? "bg-primary border-primary text-primary-foreground font-semibold"
                  : "bg-card hover:bg-muted",
              )}
            />
          ))}
        </div>
      </div>
      <div className="space-y-2">
        <p className={TITULO}>{enLocal ? "A qué hora" : "A qué hora (UTC)"}</p>
        <MasMenos nombre="Hora" valor={elegido.hora} max={23} onCambiar={(h) => programar(elegido.dia, h)}>
          <span aria-live="polite" className="font-display text-tf-title tf-tnum w-18 text-center font-semibold">
            {hora(elegido.hora)}
          </span>
        </MasMenos>
        <p className="text-tf-meta text-muted-foreground text-pretty">
          Sale a partir de esa hora; puede tardar hasta cuatro.
          {enLocal ? " Con el cambio de hora de marzo y octubre se mueve una hora." : null}
        </p>
      </div>
      <ParaQuien metodo={metodo} programacion={programacion} />
    </section>
  );
}

/** El correo de esta semana con las cifras de verdad: lo que leería quien lo reciba. */
function Previa({ metodo, programacion }: { metodo: Metodo; programacion: GuardarProgramacion }) {
  const { id, programado } = metodo;
  const vista = useVistaPreviaInforme(id, true);
  const { data } = vista;
  const anio = data ? contarAnio(data, formatCurrency) : null;
  const { activo, dia_semana, hora_utc } = programacion;
  const proxima = proximaEntrega(dia_semana, hora_utc);
  const cuando = formatPartesDia(proxima, { weekday: "long", day: "numeric" });
  return (
    <section aria-label="Lo que contaría" className="flex min-w-0 flex-col xl:items-center">
      <div className="w-full max-w-md space-y-3">
        <p aria-live="polite" className="font-semibold">
          {activo
            ? `El próximo sale el ${cuando} a las ${formatHoraMinuto(proxima)}.`
            : "Está apagado: no sale ninguno."}
        </p>
        {data ? (
          <div className={cn("rounded-xl border p-5.5", activo ? "bg-card" : "border-input border-dashed")}>
            <p className="font-display text-tf-title font-semibold">Tu semana</p>
            {data.vacio ? (
              <p className="text-tf-body text-muted-foreground mt-2 text-pretty">
                Ahora mismo no hay nada que contar. Una semana así no se envía.
              </p>
            ) : (
              <>
                {anio ? <p className="text-tf-body mt-2 text-pretty">{anio}</p> : null}
                <ul className="mt-2">
                  {contarInforme(data, formatCurrency).map(({ cifra, texto, urge }) => (
                    <li key={texto} className="text-tf-body flex items-baseline gap-3 border-t py-2.5 first:border-t-0">
                      <strong
                        className={cn(
                          "font-display text-tf-title tf-tnum w-9 flex-none font-semibold",
                          urge ? "text-warning" : null,
                        )}
                      >
                        {formatNumber(cifra)}
                      </strong>
                      {texto}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        ) : vista.isError ? (
          <PanelError
            variant="inline"
            title="No se pudo leer lo que contaría"
            error={vista.error}
            onRetry={() => void vista.refetch()}
          />
        ) : (
          <Skeleton className="h-56 w-full" />
        )}
        <p className="text-tf-meta text-muted-foreground text-pretty">
          Lleva el mismo resumen en PDF, para reenviarlo.
          {programado?.ultimo_envio_at
            ? ` El último, el ${formatDateTime(programado.ultimo_envio_at)}: ${explicarEstado(programado.ultimo_estado ?? "")}`
            : null}
        </p>
      </div>
    </section>
  );
}
