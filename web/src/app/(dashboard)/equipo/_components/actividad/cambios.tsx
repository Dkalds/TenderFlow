"use client";

/**
 * Lo que ha cambiado en el equipo y su configuración, no en las ofertas (CU-32): quién
 * entró, quién tocó los pesos, los NIF o las claves. Y llevárselo a Excel.
 *
 * Solo propietario y administradores: nombra a otras personas y la API responde 403 a
 * los demás. El fichero lo genera la API sobre el mismo rango.
 */

import * as React from "react";
import { Download } from "lucide-react";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { type OrganizationMember, useOrganizationMembers } from "@/hooks/use-organization";
import { useWebhooksDeEquipo } from "@/hooks/use-webhooks";
import { descargarBlob } from "@/lib/export";
import { getErrorMessage } from "@/lib/query-feedback";
import { toast } from "@/lib/toast";
import { formatHoraMinuto, formatNumber, formatPartesDia } from "@/lib/utils";
import {
  descargarCsvAuditoria,
  type EntradaAuditoria,
  type RangoAuditoria,
  TOPE_CSV_AUDITORIA,
  useAuditoriaOrganizacion,
} from "../../_hooks/use-auditoria-organizacion";
import { contarCambio, type Destino } from "../../_lib/cambios-equipo";
import { estadoDe, nombreConexion } from "../../_lib/conexiones";
import { ENLACE } from "../personas/ficha-persona";

type OnVer = (...destino: Destino) => void;

const TITULO = "font-display text-tf-title md:text-tf-display font-semibold";
/** De entrada, los de los últimos días: el resto se despliega. */
const A_LA_VISTA = 8;

export function Cambios({ organizationId, onVer }: { organizationId: number; onVer: OnVer }) {
  const [desde, setDesde] = React.useState("");
  const [hasta, setHasta] = React.useState("");
  const rango: RangoAuditoria = { desde: desde || null, hasta: hasta || null };
  const alReves = Boolean(desde && hasta && hasta < desde);
  return (
    <div className="grid gap-x-16 gap-y-10 xl:grid-cols-[minmax(0,1fr)_25rem]">
      <section aria-labelledby="equipo-cambios" className="min-w-0">
        <h2 id="equipo-cambios" className={TITULO}>
          Lo que ha cambiado en el equipo
        </h2>
        <SinRespuesta organizationId={organizationId} onVer={onVer} />
        {alReves ? null : <Lista organizationId={organizationId} rango={rango} onVer={onVer} />}
      </section>
      <section aria-labelledby="equipo-excel" className="space-y-4">
        <h2 id="equipo-excel" className={TITULO}>
          Llévatelo a Excel
        </h2>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Desde" htmlFor="cambios-desde">
            <Input
              id="cambios-desde"
              type="date"
              value={desde}
              max={hasta || undefined}
              className="bg-card h-11 md:h-10"
              onChange={({ target }) => setDesde(target.value)}
            />
          </Field>
          <Field label="Hasta" htmlFor="cambios-hasta" error={alReves ? "Es anterior a «Desde»." : undefined}>
            <Input
              id="cambios-hasta"
              type="date"
              value={hasta}
              min={desde || undefined}
              className="bg-card h-11 md:h-10"
              onChange={({ target }) => setHasta(target.value)}
            />
          </Field>
        </div>
        <Descargar organizationId={organizationId} rango={rango} parada={alReves} />
        <p className="text-tf-meta text-muted-foreground">Solo lo ven propietarios y administradores.</p>
      </section>
    </div>
  );
}

/** Un programa que ha dejado de recibir avisos no deja rastro en la lista: se dice encima. */
function SinRespuesta({ organizationId, onVer }: { organizationId: number; onVer: OnVer }) {
  const { data } = useWebhooksDeEquipo(organizationId);
  const caidas = data?.filter((conexion) => /rota|parada/.test(estadoDe(conexion))) ?? [];
  if (!caidas.length) return null;
  return (
    <p className="bg-sol/25 text-tf-body mt-3 flex min-h-12 items-center justify-between gap-3 rounded-md px-4 py-2">
      <span className="min-w-0 font-medium wrap-anywhere">
        {caidas.length === 1
          ? `${nombreConexion(caidas[0])} no responde`
          : `${formatNumber(caidas.length)} programas no responden`}
      </span>
      <button
        type="button"
        onClick={() => onVer("integraciones")}
        className={`${ENLACE} diana-tactil flex-none cursor-pointer`}
      >
        Arreglar
      </button>
    </p>
  );
}

function Descargar({
  organizationId,
  rango,
  parada,
}: {
  organizationId: number;
  rango: RangoAuditoria;
  parada: boolean;
}) {
  const [descargando, empezar] = React.useTransition();
  const descargar = () =>
    empezar(async () => {
      try {
        const { blob, filas } = await descargarCsvAuditoria(organizationId, rango);
        descargarBlob(`cambios-equipo-${organizationId}.csv`, blob, "auditoria-organizacion");
        if (filas >= TOPE_CSV_AUDITORIA)
          toast.warning(
            `Van los ${formatNumber(TOPE_CSV_AUDITORIA)} cambios más recientes. Acota las fechas para llevarte los anteriores.`,
          );
        else toast.success(`Descargado: ${formatNumber(filas)} ${filas === 1 ? "cambio" : "cambios"}.`);
      } catch (fallo) {
        toast.error(getErrorMessage(fallo, "accion"));
      }
    });
  return (
    <Button variant="outline" className="bg-card h-11 w-full" disabled={descargando || parada} onClick={descargar}>
      <Download aria-hidden="true" />
      {descargando ? "Preparando…" : "Descargar los cambios"}
    </Button>
  );
}

function Lista({ organizationId, rango, onVer }: { organizationId: number; rango: RangoAuditoria; onVer: OnVer }) {
  const rastro = useAuditoriaOrganizacion(organizationId, rango);
  const miembros = useOrganizationMembers(organizationId, { errorEnLinea: true });
  const [todos, setTodos] = React.useState(false);
  if (rastro.isPending) return <Skeleton className="mt-4 h-72 w-full" />;
  if (rastro.isError)
    return (
      <PanelError
        variant="inline"
        title="No se pudo cargar lo que ha cambiado"
        error={rastro.error}
        onRetry={() => void rastro.refetch()}
      />
    );
  const entradas = rastro.data.pages.flatMap(({ items }) => items);
  if (!entradas.length)
    return (
      <PanelEmpty
        size="sm"
        title={rango.desde || rango.hasta ? "Nada cambió en esas fechas" : "Todavía no ha cambiado nada"}
        hint="Aquí sale quién entra y quién se va, y quién toca la empresa, el método o las conexiones."
      />
    );
  const quedan = !todos && entradas.length > A_LA_VISTA;
  return (
    <>
      <ul className="mt-3 divide-y border-y">
        {(todos ? entradas : entradas.slice(0, A_LA_VISTA)).map((entrada) => (
          <Fila key={entrada.id} entrada={entrada} miembros={miembros.data ?? []} onVer={onVer} />
        ))}
      </ul>
      {quedan || rastro.hasNextPage ? (
        <Button
          variant="link"
          className="h-11 px-0 md:h-9"
          disabled={rastro.isFetchingNextPage}
          onClick={() => {
            setTodos(true);
            if (!quedan) void rastro.fetchNextPage();
          }}
        >
          {rastro.isFetchingNextPage ? "Cargando…" : "Ver los anteriores"}
        </Button>
      ) : null}
    </>
  );
}

function Fila({
  entrada,
  miembros,
  onVer,
}: {
  entrada: EntradaAuditoria;
  miembros: readonly OrganizationMember[];
  onVer: OnVer;
}) {
  const { quien, que, destino, aviso } = contarCambio(entrada, miembros);
  return (
    <li className="text-tf-body grid min-h-12 grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-x-3 py-2 md:grid-cols-[4.5rem_3.5rem_minmax(0,1fr)_auto]">
      <time dateTime={entrada.ts} className="tf-tnum text-muted-foreground contents">
        <span>{diaDe(entrada.ts)}</span>
        <span className="max-md:sr-only">{formatHoraMinuto(entrada.ts)}</span>
      </time>
      <span className="min-w-0 text-pretty wrap-anywhere">
        {quien} {que}
        {aviso ? <span className="text-warning font-medium"> · {aviso}</span> : null}
      </span>
      {destino ? (
        <button
          type="button"
          aria-label={`Ver: ${quien} ${que}`}
          onClick={() => onVer(...destino)}
          className={`${ENLACE} diana-tactil cursor-pointer`}
        >
          Ver
        </button>
      ) : null}
    </li>
  );
}

/** El día del navegador, como el resto de fechas: «hoy», «ayer», «vie 9» o, si ya queda lejos, «9 oct». */
function diaDe(ts: string): string {
  const fecha = new Date(ts);
  const hoy = new Date();
  const medianoche = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const dias = Math.round((medianoche(hoy) - medianoche(fecha)) / 86_400_000);
  if (dias <= 0) return "hoy";
  if (dias === 1) return "ayer";
  if (dias < 7) return formatPartesDia(fecha, { weekday: "short", day: "numeric" });
  return formatPartesDia(fecha, {
    day: "numeric",
    month: "short",
    ...(fecha.getFullYear() === hoy.getFullYear() ? {} : { year: "2-digit" }),
  });
}
