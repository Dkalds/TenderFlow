"use client";

/**
 * Duplicados dudosos (ADR-026): pares que el detector sospecha que son el mismo
 * contrato publicado dos veces. Los decide solos el cierre de cada pasada
 * (`services/dedupe_revision.py`); aquí se ve con qué motivo y se cambia lo que
 * esté mal, y lo que decide una persona no lo vuelve a tocar ninguna regla.
 *
 * - **Es el mismo**: la fila sale de los listados y de las métricas. Su ficha
 *   sigue respondiendo, con el aviso de a cuál duplica.
 * - **No es el mismo**: está en los listados y cuenta.
 *
 * Patrón de `ejecuciones/dlq-card.tsx`: una sola confirmación armada a la vez,
 * un único toast por decisión y el «sin permisos» dicho en el panel. Sólo
 * administradores.
 */

import Link from "next/link";
import { useState } from "react";

import { Aviso, Panel, PanelEmpty, PanelError, PanelTitle, ROTULO_DATO } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useDebounce } from "@/hooks/use-debounce";
import { ApiError } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { formatCurrency, formatDate, formatNumber, formatPercent } from "@/lib/utils";
import {
  LIMITE_COLA,
  useDuplicadosPendientes,
  useResolverDuplicado,
  type FiltroDuplicados,
} from "../../_hooks/use-revision";
import { BotonesDecision, InsigniaPendientes } from "../cola";
import { motivoDuplicado } from "./reglas";

type Par = Schemas["DuplicadoPendiente"];

const TODOS = "todos";

const ESTADOS: Record<NonNullable<FiltroDuplicados["estado"]>, string> = {
  pending: "Sin decidir",
  confirmed: "Es el mismo",
  rejected: "Son distintos",
};

const OPCIONES = [
  { aceptar: true, pedir: "Es el mismo", confirmar: "Sí, es el mismo" },
  { aceptar: false, pedir: "No es el mismo", confirmar: "Sí, son distintos" },
];

function Lado({
  rotulo,
  id,
  titulo,
  fuente,
  organo,
  fecha,
  importe,
}: {
  rotulo: string;
  id: string;
  titulo?: string | null;
  fuente?: string | null;
  organo?: string | null;
  fecha?: string | null;
  importe?: number | null;
}) {
  return (
    <div className="min-w-0 space-y-0.5">
      <p className={ROTULO_DATO}>{rotulo}</p>
      <p className="text-tf-body font-medium">{titulo ?? "Sin título"}</p>
      <p className="truncate text-tf-meta text-muted-foreground">{organo ?? "Órgano sin informar"}</p>
      <p className="text-tf-meta text-muted-foreground">
        {/* Las dos fichas, a un clic: es donde se ve si son el mismo contrato. */}
        <Link
          href={`/detalle?lic=${encodeURIComponent(id)}`}
          className="font-mono break-all underline decoration-divider underline-offset-4 hover:text-foreground"
        >
          {id}
        </Link>{" "}
        · {fuente ?? "fuente desconocida"} · {formatDate(fecha)} ·{" "}
        {formatCurrency(importe)}
      </p>
    </div>
  );
}

/** `pendientes`: los que esperan a una persona en toda la cola, de la calidad del dato. */
export function RevisionDuplicadosCard({ pendientes }: { pendientes?: number | null }) {
  const [confirmando, setConfirmando] = useState<{ id: string; aceptar: boolean } | null>(null);
  const [estado, setEstado] = useState<FiltroDuplicados["estado"]>();
  const [busqueda, setBusqueda] = useState("");
  const [offset, setOffset] = useState(0);
  const q = useDebounce(busqueda.trim(), 300) || undefined;
  const { data, isLoading, error, refetch } = useDuplicadosPendientes({ estado, q, offset });
  const resolver = useResolverDuplicado();

  const items: Par[] = data?.items ?? [];
  const coincidencias = data?.total ?? 0;
  const filtrado = estado !== undefined || q !== undefined;
  const hayPaginas = offset > 0 || coincidencias > items.length;
  const sinPermiso = error instanceof ApiError && error.status === 403;

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Duplicados dudosos"
        actions={<InsigniaPendientes n={pendientes} />}
      />
      <p className="mb-3 max-w-prose text-tf-meta text-muted-foreground">
        Pares que parecen el mismo contrato publicado dos veces. Se deciden solos con cada actualización de datos; si uno
        está mal, cámbialo aquí y se queda como tú digas.
      </p>
      {!sinPermiso && (items.length > 0 || filtrado || offset > 0) && (
        <div className="mb-3 flex flex-wrap gap-2">
          <Input
            type="search"
            aria-label="Buscar duplicados por identificador o título"
            placeholder="Buscar por identificador o título"
            value={busqueda}
            onChange={(e) => {
              setBusqueda(e.target.value);
              setOffset(0);
            }}
            className="w-full sm:w-72"
          />
          <Select
            value={estado ?? TODOS}
            onValueChange={(valor) => {
              setEstado(valor === TODOS ? undefined : (valor as FiltroDuplicados["estado"]));
              setOffset(0);
            }}
          >
            <SelectTrigger aria-label="Filtrar duplicados por decisión" className="w-full sm:w-44">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={TODOS}>Todos</SelectItem>
              {Object.entries(ESTADOS).map(([valor, texto]) => (
                <SelectItem key={valor} value={valor}>
                  {texto}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      {sinPermiso ? (
        <Aviso tone="info">Sólo los administradores pueden revisar los duplicados.</Aviso>
      ) : error ? (
        <PanelError variant="inline" title="No se pudo cargar la cola" error={error} onRetry={() => void refetch()} />
      ) : isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : items.length === 0 && (filtrado || offset > 0) ? (
        <PanelEmpty size="sm" title="Ningún par coincide" hint="Prueba con otro filtro o con otra búsqueda." />
      ) : items.length === 0 ? (
        <PanelEmpty size="sm" title="No hay nada pendiente" hint="Ningún par espera una decisión." />
      ) : (
        <ul className="divide-y divide-divider rounded-md border border-divider" aria-label="Pares dudosos">
          {items.map((par) => {
            const id = par.licitacion_id;
            const decidido = par.estado === "confirmed" ? true : par.estado === "rejected" ? false : null;
            return (
              <li key={id} className="space-y-3 p-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Lado
                    rotulo="Se queda"
                    id={par.canonical_id}
                    titulo={par.titulo_canonica}
                    fuente={par.fuente_canonica}
                    organo={par.organo_canonica}
                    fecha={par.fecha_publicacion_canonica}
                    importe={par.importe_canonica}
                  />
                  <Lado
                    rotulo={decidido ? "Duplicado" : "Posible duplicado"}
                    id={id}
                    titulo={par.titulo}
                    fuente={par.fuente}
                    organo={par.organo}
                    fecha={par.fecha_publicacion}
                    importe={par.importe}
                  />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-tf-meta text-muted-foreground">
                    {!par.regla ? (
                      <>Confianza {formatPercent(par.confianza * 100, 0)}</>
                    ) : (
                      <>
                        <span className="font-medium text-foreground">{ESTADOS[par.estado ?? "pending"]}</span>:{" "}
                        {motivoDuplicado(par.regla)}
                      </>
                    )}
                  </span>
                  <BotonesDecision
                    opciones={OPCIONES.filter((o) => o.aceptar !== decidido)}
                    sujeto={id}
                    armada={confirmando?.id === id ? confirmando.aceptar : null}
                    ocupado={resolver.isPending}
                    onArmar={(aceptar) => setConfirmando(aceptar === null ? null : { id, aceptar })}
                    onConfirmar={(aceptar) =>
                      resolver.mutate({ id, aceptar }, { onSettled: () => setConfirmando(null) })
                    }
                  />
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {data && !error && hayPaginas && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="tf-tnum text-tf-meta text-muted-foreground">
            {items.length > 0
              ? `Se enseñan ${formatNumber(offset + 1)}–${formatNumber(offset + items.length)} de ${formatNumber(coincidencias)}.`
              : `${formatNumber(coincidencias)} en total.`}
          </p>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - LIMITE_COLA))}
            >
              Anteriores
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={offset + LIMITE_COLA >= coincidencias}
              onClick={() => setOffset(offset + LIMITE_COLA)}
            >
              Siguientes
            </Button>
          </div>
        </div>
      )}
    </Panel>
  );
}
