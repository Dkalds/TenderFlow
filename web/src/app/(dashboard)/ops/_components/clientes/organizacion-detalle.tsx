"use client";

/** Lo que se ve al desplegar una organización: su gente, sus oportunidades y qué hace con los avisos. */

import { ROLE_LABELS } from "@/app/(dashboard)/equipo/_lib/etiquetas";
import { SectionTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { formatDateTime, formatNumber, formatRelativeTime } from "@/lib/utils";
import type { OrganizacionCliente, PersonaCliente } from "../../_hooks/use-organizaciones";

const FASES = [
  ["abiertas", "Abiertas"],
  ["presentadas", "Presentadas"],
  ["ganadas", "Ganadas"],
  ["perdidas", "Perdidas"],
  ["retiradas", "Retiradas"],
] as const satisfies ReadonlyArray<readonly [keyof OrganizacionCliente["oportunidades"], string]>;

export type AbrirFicha = (userId: number) => void;

export const contar = (n: number, uno: string, varios: string) => `${formatNumber(n)} ${n === 1 ? uno : varios}`;

export const totalOportunidades = (org: OrganizacionCliente) =>
  FASES.reduce((suma, [fase]) => suma + org.oportunidades[fase], 0);

/** Sin acceso guardado no se dice «nunca»: el registro de accesos se purga. */
export function UltimoUso({ valor }: { valor: string | null }) {
  if (!valor) return <span className="text-muted-foreground">Sin registro</span>;
  return (
    <Pista contenido={formatDateTime(valor)}>
      <time dateTime={valor} className="whitespace-nowrap">
        {formatRelativeTime(valor)}
      </time>
    </Pista>
  );
}

export function NombrePersona({ persona, onAbrirFicha }: { persona: PersonaCliente; onAbrirFicha: AbrirFicha }) {
  return (
    <Button variant="link" size="xs" className="px-0" onClick={() => onAbrirFicha(persona.user_id)}>
      {persona.nombre ?? `Cuenta ${persona.user_id}`}
    </Button>
  );
}

function Dato({ etiqueta, valor }: { etiqueta: string; valor: number }) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-muted-foreground">{etiqueta}</dt>
      <dd className="tf-tnum">{formatNumber(valor)}</dd>
    </div>
  );
}

export function OrganizacionDetalle({
  org,
  diasAvisos,
  onAbrirFicha,
}: {
  org: OrganizacionCliente;
  diasAvisos: number;
  onAbrirFicha: AbrirFicha;
}) {
  return (
    // En el móvil la tabla es más ancha que la pantalla: sin tope, las cifras quedan fuera.
    <div className="text-tf-meta grid gap-6 py-2 max-md:max-w-72 md:grid-cols-3">
      <section>
        <SectionTitle>Miembros</SectionTitle>
        <ul className="space-y-2">
          {org.miembros.map((miembro) => (
            <li key={miembro.user_id}>
              <div className="break-words">
                <NombrePersona persona={miembro} onAbrirFicha={onAbrirFicha} />
              </div>
              <div className="text-muted-foreground">
                {ROLE_LABELS[miembro.rol as keyof typeof ROLE_LABELS] ?? miembro.rol} ·{" "}
                <UltimoUso valor={miembro.ultimo_uso} />
              </div>
            </li>
          ))}
        </ul>
        {org.invitaciones > 0 && (
          <p className="text-muted-foreground mt-2">
            {contar(org.invitaciones, "invitación pendiente", "invitaciones pendientes")}
          </p>
        )}
      </section>

      <section>
        <SectionTitle>Oportunidades</SectionTitle>
        {totalOportunidades(org) === 0 ? (
          <p className="text-muted-foreground">Aún no ha abierto ninguna.</p>
        ) : (
          <dl className="space-y-1">
            {FASES.map(([fase, etiqueta]) => (
              <Dato key={fase} etiqueta={etiqueta} valor={org.oportunidades[fase]} />
            ))}
          </dl>
        )}
        {org.retiradas_por_motivo.length > 0 && (
          <>
            <SectionTitle className="mt-4">Por qué las retiró</SectionTitle>
            <dl className="space-y-1">
              {org.retiradas_por_motivo.map(({ motivo, n }) => (
                <Dato key={motivo} etiqueta={etiquetaMotivo(motivo)} valor={n} />
              ))}
            </dl>
          </>
        )}
      </section>

      <section>
        <SectionTitle>Avisos y uso</SectionTitle>
        <dl className="space-y-1">
          <Dato etiqueta="Alertas activas" valor={org.reglas_activas} />
          <Dato etiqueta={`Licitaciones avisadas en ${diasAvisos} días`} valor={org.avisos} />
          <Dato etiqueta="De ellas, abiertas o descartadas" valor={org.avisos_usados} />
          <Dato etiqueta="Acciones esta semana" valor={org.acciones.at(-1) ?? 0} />
          <Dato
            etiqueta={`Acciones en las ${org.acciones.length} últimas semanas`}
            valor={org.acciones.reduce((suma, n) => suma + n, 0)}
          />
        </dl>
      </section>
    </div>
  );
}
