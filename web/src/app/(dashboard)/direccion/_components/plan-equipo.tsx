"use client";

import { useState } from "react";
import Link from "next/link";
import { PanelError, PanelLoading, SectionTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Schemas } from "@/lib/api-types";
import { toast } from "@/lib/toast";
import { formatFechaExpediente as fecha, formatNumber } from "@/lib/utils";
import { useCargaEquipo, useGuardarDisponibilidad } from "../_hooks/use-carga-equipo";

export function CapacidadOferta({ organizationId }: { organizationId: number }) {
  const { data, error, refetch, isPending } = useCargaEquipo(organizationId);
  if (isPending) return <PanelLoading height={140} />;
  if (error) {
    return (
      <PanelError
        variant="inline"
        title="No se pudo cargar la capacidad"
        error={error}
        onRetry={() => void refetch()}
      />
    );
  }
  if (!data.plan) return <p>Necesitas una sesión personal para simular la oferta.</p>;
  return (
    <>
      {data.truncado && <p role="status">No se han incluido todas las oportunidades abiertas.</p>}
      <PlanEquipo plan={data.plan} organizationId={organizationId} hoy={data.hoy} />
    </>
  );
}

function Disponibilidad({ persona, org }: { persona: Schemas["PersonaPlan"]; org: number }) {
  const guardar = useGuardarDisponibilidad(org);
  const [dias, setDias] = useState(persona.ausencias);
  const [dia, setDia] = useState("");
  return (
    <form
      className="space-y-2 py-2"
      onSubmit={(e) => {
        e.preventDefault();
        const horas = new FormData(e.currentTarget).get("horas");
        const ausencias = dia && !dias.includes(dia) ? [...dias, dia] : dias;
        guardar.mutate(
          { user_id: persona.user_id, horas_semanales: horas ? Number(horas) : null, ausencias },
          {
            onSuccess: (datos) => {
              setDias(datos.ausencias);
              setDia("");
              toast.success("Disponibilidad guardada");
            },
          },
        );
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <label htmlFor="horas-semanales">
          Horas semanales
          <Input
            id="horas-semanales"
            name="horas"
            type="number"
            min="0"
            step="0.01"
            max="120"
            defaultValue={persona.horas_semanales ?? ""}
          />
        </label>
        <label htmlFor="dia-ausencia">
          Día de ausencia
          <Input id="dia-ausencia" type="date" value={dia} onChange={(e) => setDia(e.target.value)} />
        </label>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!dia || dias.includes(dia)}
          onClick={() => {
            setDias([...dias, dia].sort());
            setDia("");
          }}
        >
          Añadir día
        </Button>
        <Button type="submit" size="sm" disabled={guardar.isPending}>
          Guardar disponibilidad
        </Button>
      </div>
      <div className="flex flex-wrap gap-2">
        {dias.map((d) => (
          <Button
            key={d}
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setDias(dias.filter((i) => i !== d))}
          >
            Quitar {fecha(d)}
          </Button>
        ))}
      </div>
    </form>
  );
}

function FechasPlan({ tramo }: { tramo: Schemas["TramoOferta"] }) {
  return (
    <>
      {tramo.inicio &&
        (tramo.inicio === tramo.fin ? fecha(tramo.inicio) : `${fecha(tramo.inicio)} – ${fecha(tramo.fin)}`)}
      {tramo.conflicto && (
        <span className="text-warning block">
          {tramo.conflicto}
          {tramo.sin_cabida ? ` · ${formatNumber(tramo.sin_cabida)} h sin encajar` : ""}
        </span>
      )}
    </>
  );
}

export function PlanEquipo({
  plan,
  organizationId,
  hoy,
}: {
  plan: Schemas["PlanCapacidad"];
  organizationId: number;
  hoy: string;
}) {
  const [id, setId] = useState(plan.personas[0]?.user_id);
  const [oferta, setOferta] = useState<Parameters<typeof useCargaEquipo>[1]>(null);
  const consulta = useCargaEquipo(organizationId, oferta);
  const vista = (oferta && consulta.data?.plan) || plan;
  const persona = plan.personas.find((p) => p.user_id === id) ?? plan.personas[0];
  if (!persona) return null;
  return (
    <section id="capacidad" className="text-tf-meta border-divider mb-5 space-y-3 border-y py-4">
      <SectionTitle>Capacidad semanal</SectionTitle>
      <p className="text-muted-foreground">
        Horas estimadas de tareas abiertas frente a las disponibles desde hoy hasta el {fecha(plan.hasta)}. Se reparten
        de lunes a viernes, descontando ausencias, desde el cierre hacia atrás. Si hay hora de cierre, se reserva hasta
        la víspera. Las tareas previas terminan antes de que empiece la siguiente.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <label>
          Persona
          <select
            className="border-input bg-background block h-9 max-w-full rounded-md border px-2"
            value={persona.user_id}
            onChange={(e) => {
              setId(Number(e.target.value));
              setOferta(null);
            }}
          >
            {plan.personas.map((p) => (
              <option key={p.user_id} value={p.user_id}>
                {p.nombre}
              </option>
            ))}
          </select>
        </label>
        <span className="py-2">
          {persona.horas_semanales == null
            ? "Sin disponibilidad declarada"
            : `${formatNumber(persona.horas_semanales)} h por semana`}
        </span>
      </div>
      <details>
        <summary className="text-primary cursor-pointer hover:underline">Editar disponibilidad y ausencias</summary>
        <Disponibilidad
          key={`${persona.user_id}:${persona.horas_semanales}:${persona.ausencias.join()}`}
          persona={persona}
          org={organizationId}
        />
      </details>
      <form
        className="flex flex-wrap items-end gap-2"
        onChange={() => setOferta(null)}
        onSubmit={(e) => {
          e.preventDefault();
          const datos = new FormData(e.currentTarget);
          setOferta({
            simular_persona: persona.user_id,
            simular_horas: Number(datos.get("horas")),
            simular_cierre: String(datos.get("cierre")),
          });
        }}
      >
        <label htmlFor="horas-oferta">
          Horas de la nueva oferta
          <Input id="horas-oferta" name="horas" type="number" min="0.01" max="10000" step="0.01" required />
        </label>
        <label htmlFor="cierre-oferta">
          Último día de trabajo
          <Input id="cierre-oferta" name="cierre" type="date" min={hoy} max={plan.hasta} required />
        </label>
        <Button type="submit" size="sm" disabled={!!oferta && consulta.isFetching}>
          Simular oferta
        </Button>
        {oferta && (
          <Button type="reset" size="sm" variant="outline" onClick={() => setOferta(null)}>
            Quitar simulación
          </Button>
        )}
      </form>
      {oferta && consulta.isError ? (
        <PanelError
          variant="inline"
          title="No se pudo simular"
          error={consulta.error}
          onRetry={() => void consulta.refetch()}
        />
      ) : oferta && consulta.isPending ? (
        <p role="status">Calculando disponibilidad…</p>
      ) : vista.simulacion ? (
        <p role="status">
          Oferta simulada para {persona.nombre} · {formatNumber(vista.simulacion.horas)} h.{" "}
          <FechasPlan tramo={vista.simulacion} />
        </p>
      ) : null}
      <Table aria-label="Horas planificadas y disponibles por semana">
        <TableHeader>
          <TableRow>
            <TableHead>Persona</TableHead>
            {persona.semanas.map((s) => (
              <TableHead className="text-right whitespace-nowrap" key={s.lunes}>
                {fecha(s.lunes)}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {vista.personas.map((p) => (
            <TableRow key={p.user_id}>
              <TableCell className="font-medium whitespace-nowrap">{p.nombre}</TableCell>
              {p.semanas.map((s) => (
                <TableCell key={s.lunes} className="tf-tnum text-right whitespace-nowrap">
                  {s.disponibles === null ? (
                    "Sin datos"
                  ) : (
                    <>
                      {formatNumber(s.comprometidas)}
                      {s.adicionales > 0 && <strong className="text-primary"> + {formatNumber(s.adicionales)}</strong>}
                      {" / "}
                      {formatNumber(s.disponibles)} h
                      {s.sin_cabida > 0 && (
                        <span className="text-warning block">{formatNumber(s.sin_cabida)} h sin encajar</span>
                      )}
                    </>
                  )}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <SectionTitle>Plan de tareas y conflictos</SectionTitle>
      {plan.tareas.length === 0 && <p>Sin tareas abiertas en ofertas pendientes de presentar.</p>}
      <ul className="divide-divider divide-y">
        {plan.tareas.map((t) => (
          <li key={t.tarea_id} className="flex flex-wrap justify-between gap-2 py-2">
            <div>
              <Link className="text-primary hover:underline" href={`/oportunidades/${t.pursuit_id}#tareas-oferta`}>
                {t.titulo}
                {t.oportunidad && ` · ${t.oportunidad}`}
              </Link>
              <p className="text-muted-foreground">
                {plan.personas.find((p) => p.user_id === t.user_id)?.nombre ?? "Sin asignación activa"}
                {t.horas != null && ` · ${formatNumber(t.horas)} h`}
                {t.cierre && ` · Cierre: ${fecha(t.cierre)}`}
                {t.limite && ` · Límite: ${fecha(t.limite)}`}
              </p>
            </div>
            <div>
              <FechasPlan tramo={t} />
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
