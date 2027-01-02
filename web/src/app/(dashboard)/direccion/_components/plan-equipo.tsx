"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { Panel, PanelError, PanelLoading, PanelTitle, SectionTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { Schemas } from "@/lib/api-types";
import { cn, formatFechaExpediente as fecha, formatNumber } from "@/lib/utils";
import { useCargaEquipo } from "../_hooks/use-carga-equipo";
import { CapacidadSemanal } from "./capacidad-semanal";
import { DisponibilidadPersona } from "./disponibilidad-persona";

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

function FechasPlan({ tramo, aviso }: { tramo: Schemas["TramoOferta"]; aviso?: string | null }) {
  const avisos = [aviso, tramo.sin_cabida && `${formatNumber(tramo.sin_cabida)} h sin encajar`].filter(Boolean);
  return (
    <>
      {tramo.inicio &&
        (tramo.inicio === tramo.fin ? fecha(tramo.inicio) : `${fecha(tramo.inicio)} – ${fecha(tramo.fin)}`)}
      {avisos.length > 0 && <span className="text-warning block font-medium">{avisos.join(" · ")}</span>}
    </>
  );
}

/** Por lo que les pasa, y lo que no tiene problema, al final: dicho en cada fila, el mismo aviso salía ocho veces. */
function porConflicto(tareas: Schemas["PlanCapacidad"]["tareas"]) {
  const conflictos = new Set(tareas.map(({ conflicto }) => conflicto ?? ""));
  if (conflictos.delete("")) conflictos.add("");
  return [...conflictos].map((rotulo) => ({
    rotulo,
    suyas: tareas.filter(({ conflicto }) => (conflicto ?? "") === rotulo),
  }));
}

/** Una parte del plan: hoja propia en Dirección, apartado con filete dentro de la oferta. */
function Apartado({
  enPaneles,
  id,
  titulo,
  children,
}: {
  enPaneles: boolean;
  id?: string;
  titulo: string;
  children: ReactNode;
}) {
  if (enPaneles) {
    return (
      <Panel>
        <PanelTitle as="h2" id={id} title={titulo} />
        <div className="space-y-5">{children}</div>
      </Panel>
    );
  }
  return (
    <section id={id} className="border-divider space-y-4 not-first:mt-6 not-first:border-t not-first:pt-4">
      <SectionTitle>{titulo}</SectionTitle>
      {children}
    </section>
  );
}

export function PlanEquipo({
  plan,
  organizationId,
  hoy,
  personaInicial,
  enPaneles = false,
}: {
  plan: Schemas["PlanCapacidad"];
  organizationId: number;
  hoy: string;
  /** De quién se abren las horas; sin nadie, de la primera persona del plan. */
  personaInicial?: number;
  /** Dirección lo pinta suelto en la página; la ficha de la oferta, dentro de su propia hoja. */
  enPaneles?: boolean;
}) {
  const [id, setId] = useState(personaInicial ?? plan.personas[0]?.user_id);
  const [oferta, setOferta] = useState<Parameters<typeof useCargaEquipo>[1]>(null);
  const consulta = useCargaEquipo(organizationId, oferta);
  const vista = (oferta && consulta.data?.plan) || plan;
  const persona = plan.personas.find((p) => p.user_id === id) ?? plan.personas[0];
  if (!persona) return null;
  return (
    <>
      <Apartado enPaneles={enPaneles} id="capacidad" titulo="Capacidad semanal">
        <div className="text-tf-body text-muted-foreground max-w-[80ch]">
          <p>Horas de tareas abiertas frente a las disponibles, hasta el {fecha(plan.hasta)}.</p>
          <details className="text-tf-meta mt-1">
            <summary className="hover:text-foreground cursor-pointer select-none">Cómo se calcula</summary>
            <p className="mt-1 max-w-[80ch] leading-relaxed">
              Las horas se reparten de lunes a viernes, descontando ausencias, desde el cierre hacia atrás. Si hay hora
              de cierre, se reserva hasta la víspera. Las tareas previas terminan antes de que empiece la siguiente.
            </p>
          </details>
        </div>

        <CapacidadSemanal personas={vista.personas} />

        <div className="border-divider grid gap-x-10 gap-y-6 border-t pt-4 lg:grid-cols-2">
          <div className="space-y-3">
            <h3 className="text-tf-body font-semibold">Horas de cada persona</h3>
            <div className="flex flex-wrap items-end gap-3">
              <div className="space-y-1.5">
                <span id="persona-plan" className={ETIQUETA_CAMPO}>
                  Persona
                </span>
                <Select
                  value={String(persona.user_id)}
                  onValueChange={(valor) => {
                    setId(Number(valor));
                    setOferta(null);
                  }}
                >
                  <SelectTrigger aria-labelledby="persona-plan" className="w-56 max-w-full">
                    <SelectValue>{persona.nombre}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    {plan.personas.map((p) => (
                      <SelectItem key={p.user_id} value={String(p.user_id)}>
                        {p.nombre}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <span className="text-tf-body text-muted-foreground py-2">
                {persona.horas_semanales == null
                  ? "Sin disponibilidad declarada"
                  : `${formatNumber(persona.horas_semanales)} h por semana`}
              </span>
            </div>
            <details open={persona.horas_semanales == null || undefined}>
              <summary className="text-tf-body text-primary w-fit cursor-pointer font-medium hover:underline">
                Editar disponibilidad y ausencias
              </summary>
              <DisponibilidadPersona
                key={`${persona.user_id}:${persona.horas_semanales}:${persona.ausencias.join()}`}
                persona={persona}
                org={organizationId}
              />
            </details>
          </div>

          <form
            className="space-y-3"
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
            <h3 className="text-tf-body font-semibold">¿Cabe otra oferta para {persona.nombre}?</h3>
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Horas de la nueva oferta" htmlFor="horas-oferta" className="w-44">
                <Input id="horas-oferta" name="horas" type="number" min="0.01" max="10000" step="0.01" required />
              </Field>
              <Field label="Último día de trabajo" htmlFor="cierre-oferta" className="w-44">
                <Input id="cierre-oferta" name="cierre" type="date" min={hoy} max={plan.hasta} required />
              </Field>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" size="sm" variant="outline" disabled={!!oferta && consulta.isFetching}>
                Simular oferta
              </Button>
              {oferta && (
                <Button type="reset" size="sm" variant="ghost" onClick={() => setOferta(null)}>
                  Quitar simulación
                </Button>
              )}
            </div>
            {oferta && consulta.isError ? (
              <PanelError
                variant="inline"
                title="No se pudo simular"
                error={consulta.error}
                onRetry={() => void consulta.refetch()}
              />
            ) : oferta && consulta.isPending ? (
              <p role="status" className="text-tf-body">
                Calculando disponibilidad…
              </p>
            ) : vista.simulacion ? (
              <p role="status" className="text-tf-body">
                Oferta simulada para {persona.nombre} · {formatNumber(vista.simulacion.horas)} h.{" "}
                <FechasPlan tramo={vista.simulacion} aviso={vista.simulacion.conflicto} />
              </p>
            ) : null}
          </form>
        </div>
      </Apartado>

      <Apartado enPaneles={enPaneles} titulo="Plan de tareas y conflictos">
        {plan.tareas.length === 0 ? (
          <p className="text-tf-body text-muted-foreground">Sin tareas abiertas en ofertas pendientes de presentar.</p>
        ) : (
          porConflicto(plan.tareas).map(({ rotulo, suyas }) => (
            <div key={rotulo}>
              <h3 className={cn("text-tf-body font-semibold", rotulo && "text-warning")}>
                {rotulo || "Planificadas"} <span className="tf-tnum font-normal">({formatNumber(suyas.length)})</span>
              </h3>
              <ul className="divide-divider-subtle divide-y">
                {suyas.map((t) => (
                  <li
                    key={t.tarea_id}
                    className="grid gap-x-6 gap-y-1 py-2.5 md:grid-cols-[minmax(0,1fr)_auto] md:items-baseline"
                  >
                    <div className="min-w-0">
                      <Link
                        className="text-tf-body hover:text-primary block font-medium hover:underline"
                        href={`/oportunidades/${t.pursuit_id}#tareas-oferta`}
                      >
                        {t.titulo}{" "}
                        {t.oportunidad && <span className="text-muted-foreground font-normal">· {t.oportunidad}</span>}
                      </Link>
                      {/* Sin nadie asignado no se escribe aquí: lo dice el rótulo del grupo. */}
                      <p className="tf-tnum text-tf-meta text-muted-foreground mt-0.5">
                        {[
                          t.user_id != null &&
                            (plan.personas.find((p) => p.user_id === t.user_id)?.nombre ?? "Sin asignación activa"),
                          t.horas != null && `${formatNumber(t.horas)} h`,
                          t.limite && `Límite: ${fecha(t.limite)}`,
                          t.cierre && `Cierre: ${fecha(t.cierre)}`,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                    </div>
                    <div className="tf-tnum text-tf-meta md:text-right">
                      <FechasPlan tramo={t} />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ))
        )}
      </Apartado>
    </>
  );
}
