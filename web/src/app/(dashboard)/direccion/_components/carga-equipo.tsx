"use client";

/**
 * Dirección › Equipo: a quién le sobra trabajo, quién tiene hueco y pasar una
 * oferta de uno a otro. Es la pregunta que el cuadro de resultados no responde
 * —«¿el equipo está trabajando lo que dijimos?»— y por eso es una vista.
 *
 * Arriba el reparto dibujado; los avisos por persona y las horas de cada una,
 * semana a semana, se abren debajo. Todo sale de una sola respuesta,
 * `GET /pursuits/direccion/carga` (ADR-014).
 */
import * as React from "react";
import { flushSync } from "react-dom";
import Link from "next/link";
import { ChevronDown } from "lucide-react";

import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { ApiError } from "@/lib/api-client";
import { formatNumber } from "@/lib/utils";
import { useCargaEquipo } from "../_hooks/use-carga-equipo";
import {
  bloqueInicial,
  bloquesDe,
  columnasDe,
  fraseEquipo,
  horasDelDibujo,
  sinEmpezar,
  sinHorasDeNadie,
  type Proxima,
} from "../_lib/equipo";
import { ENLACE_CAPA } from "./detalle/capa";
import { AvisosPersona } from "./equipo/avisos-persona";
import { Cubos, Leyenda } from "./equipo/cubos";
import { PasarOferta } from "./equipo/pasar-oferta";
import { PlanEquipo } from "./plan-equipo";
import { SinPermisoDireccion } from "./sin-permiso";

/** Lo que hace que la carga parezca menor de lo que es: las tareas que no suman. */
function fraseSinContar({ sin_horas, sin_fecha }: Proxima): string | null {
  const faltas = [
    sin_horas > 0 && `${formatNumber(sin_horas)} sin horas`,
    sin_fecha > 0 && `${formatNumber(sin_fecha)} sin fecha`,
  ].filter((falta) => falta !== false);
  if (faltas.length === 0) return null;
  return `${sin_horas + sin_fecha === 1 ? "Una tarea no suma" : "Hay tareas que no suman"}: ${faltas.join(" y ")}`;
}

function Reparto({ proxima, onAbrirPlan }: { proxima: Proxima; onAbrirPlan: (userId?: number) => void }) {
  const columnas = columnasDe(proxima);
  const total = horasDelDibujo(columnas);
  const [pedido, setPedido] = React.useState<string>();
  const todos = columnas.flatMap((columna) => bloquesDe(columna, total).map((bloque) => ({ columna, bloque })));
  const elegido =
    todos.find(({ bloque }) => bloque.clave === pedido) ??
    todos.find(({ bloque }) => bloque.clave === bloqueInicial(columnas, proxima.personas, total));
  const sinContar = fraseSinContar(proxima);
  if (sinEmpezar(proxima)) {
    return (
      <PanelEmpty
        size="pagina"
        title={fraseEquipo(proxima)}
        hint="Pon cuántas horas tiene cada persona y estima las tareas de cada oferta: verás quién va pasado y quién tiene hueco."
        action={
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => onAbrirPlan()}>Poner las horas</Button>
            <Button asChild variant="outline">
              <Link href="/oportunidades">Ir a las ofertas</Link>
            </Button>
          </div>
        }
      />
    );
  }
  return (
    <div className="space-y-6">
      <div>
        <h2
          aria-live="polite"
          className="font-display text-tf-title md:text-tf-hero max-w-6xl font-semibold text-balance"
        >
          {fraseEquipo(proxima)}
        </h2>
        <div className="text-tf-body mt-3 flex flex-wrap items-center gap-x-6 gap-y-1.5">
          <p className="max-md:w-full">Horas de oferta en las próximas {formatNumber(proxima.semanas)} semanas</p>
          <Leyenda />
        </div>
      </div>
      <Cubos
        columnas={columnas}
        total={total}
        elegido={elegido?.bloque.clave}
        onElegir={setPedido}
        onPonerHoras={onAbrirPlan}
      />
      {elegido ? (
        <PasarOferta
          {...elegido}
          personas={proxima.personas}
          onPasada={(userId) => setPedido(`${userId}:${elegido.bloque.ofertas[0].pursuit_id}`)}
        />
      ) : null}
      <div className="flex flex-wrap gap-x-7">
        <button type="button" className={ENLACE_CAPA} onClick={() => onAbrirPlan()}>
          Cambiar horas disponibles
        </button>
        {sinContar ? (
          <button type="button" className={ENLACE_CAPA} onClick={() => onAbrirPlan()}>
            {sinContar}
          </button>
        ) : null}
        <Link href="/equipo?tab=actividad" className={ENLACE_CAPA}>
          Ver la actividad en Equipo
        </Link>
      </div>
    </div>
  );
}

function Desplegable({
  titulo,
  abierto,
  onAlternar,
  children,
}: {
  titulo: string;
  abierto: boolean;
  onAlternar: (abierto: boolean) => void;
  children: React.ReactNode;
}) {
  // Llega al abrirlo y se queda al cerrarlo: sin contenido no habría alto que animar.
  const [puesto, setPuesto] = React.useState(abierto);
  if (abierto && !puesto) setPuesto(true);
  return (
    <details
      open={abierto}
      onToggle={(evento) => onAlternar(evento.currentTarget.open)}
      className="group border-divider border-t"
    >
      <summary className="text-tf-lede flex min-h-14 cursor-pointer list-none items-center justify-between gap-3 font-semibold underline-offset-4 hover:underline [&::-webkit-details-marker]:hidden">
        {titulo}
        <ChevronDown aria-hidden="true" className="size-5 flex-none transition-transform group-open:rotate-180" />
      </summary>
      {puesto ? <div className="space-y-4 pb-6">{children}</div> : null}
    </details>
  );
}

export function CargaEquipoView({ organizationId }: { organizationId: OrganizacionActiva }) {
  const { data, isPending, isError, error, refetch } = useCargaEquipo(organizationId);
  // `null` es «nadie lo ha tocado»: cerrado bajo el reparto y abierto si el reparto no
  // llegó. Los avisos, también si nadie ha puesto sus horas: el reparto aún no dice nada.
  const [avisos, setAvisos] = React.useState<boolean | null>(null);
  const [plan, setPlan] = React.useState<boolean | null>(null);
  /** De quién se abren las horas; `vez` lo vuelve a elegir aunque en el plan se haya cambiado de persona. */
  const [persona, setPersona] = React.useState<{ id?: number; vez: number }>({ vez: 0 });
  const finDelReparto = React.useRef<HTMLDivElement>(null);

  if (isError) {
    return error instanceof ApiError && error.status === 403 ? (
      <SinPermisoDireccion />
    ) : (
      <PanelError title="No se ha podido cargar la carga del equipo" error={error} onRetry={() => void refetch()} />
    );
  }
  if (isPending) return <Skeleton className="h-80 w-full rounded-xl" />;

  const sinReparto = !data.proxima;
  const abiertas = data.total_abiertas ?? 0;
  const abrirPlan = (userId?: number) => {
    flushSync(() => {
      if (userId != null) setPersona(({ vez }) => ({ id: userId, vez: vez + 1 }));
      setPlan(true);
    });
    // De quien faltan las horas, al campo donde se ponen: queda debajo de la tabla y no se veía.
    const campo = userId == null ? null : finDelReparto.current?.querySelector<HTMLElement>("#horas-semanales");
    (campo ?? finDelReparto.current)?.scrollIntoView?.({ block: campo ? "center" : "start" });
    (campo ?? finDelReparto.current?.querySelector("summary"))?.focus({ preventScroll: true });
  };

  return (
    <div>
      {data.truncado ? (
        <p role="status" className="text-tf-body text-warning mb-4 font-medium">
          Hay más oportunidades abiertas de las que caben en esta vista: las cifras son un mínimo.
        </p>
      ) : null}
      {data.proxima ? <Reparto proxima={data.proxima} onAbrirPlan={abrirPlan} /> : null}
      {data.plan ? (
        <div ref={finDelReparto} className="mt-6">
          <Desplegable
            titulo="Horas de cada persona, semana a semana"
            abierto={plan ?? sinReparto}
            onAlternar={setPlan}
          >
            <PlanEquipo
              key={`${data.organization_id}:${persona.vez}`}
              plan={data.plan}
              organizationId={data.organization_id}
              hoy={data.hoy}
              personaInicial={persona.id}
              enPaneles
            />
          </Desplegable>
        </div>
      ) : null}
      <Desplegable
        titulo={`${formatNumber(abiertas)} ${abiertas === 1 ? "oportunidad abierta" : "oportunidades abiertas"} hoy, persona a persona`}
        abierto={avisos ?? (!data.proxima || sinHorasDeNadie(data.proxima))}
        onAlternar={setAvisos}
      >
        <AvisosPersona carga={data} />
      </Desplegable>
    </div>
  );
}
