"use client";

import Link from "next/link";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import type { OrganizationMember } from "@/hooks/use-organization";
import { cn, formatNumber } from "@/lib/utils";
import type { RolAsignable } from "../../_lib/etiquetas";
import {
  cuandoCierra,
  inicial,
  loQueLleva,
  nombreCompleto,
  nombreCorto,
  nombreOferta,
  ofertas,
  type Pulso,
} from "../../_lib/personas";
import { EscaleraRoles } from "./escalera-roles";

/** Las que caben en la ficha; el resto está en Oportunidades. */
const A_LA_VISTA = 4;
export const ENLACE = "text-tf-body text-primary underline underline-offset-4 hover:decoration-2";

export function CabeceraFicha({
  letra,
  nombre,
  cargo,
  detalle,
  espera = false,
}: {
  letra: string;
  nombre: string;
  /** El que cada persona pone en Mi perfil. */
  cargo?: string | null;
  detalle: string;
  espera?: boolean;
}) {
  return (
    <div className="flex items-center gap-3">
      <span
        aria-hidden="true"
        className={cn(
          "font-display text-tf-title grid size-13 flex-none place-items-center rounded-full font-semibold",
          espera ? "text-warning border-2 border-dashed border-current" : "bg-rail text-rail-foreground",
        )}
      >
        {letra}
      </span>
      <div className="min-w-0">
        <h3 className="font-display text-tf-title truncate font-semibold">{nombre}</h3>
        {cargo ? <p className="text-tf-body break-words">{cargo}</p> : null}
        <p className="text-tf-body text-muted-foreground truncate">{detalle}</p>
      </div>
    </div>
  );
}

export function FichaPersona({
  persona,
  soyYo,
  pulso,
  roles,
  puedeQuitar,
  verCarga,
  ocupada,
  onRol,
  onQuitar,
}: {
  persona: OrganizationMember;
  soyYo: boolean;
  /** `undefined` mientras llega, `null` si no se pudo leer. */
  pulso: Pulso | null | undefined;
  roles: readonly RolAsignable[];
  puedeQuitar: boolean;
  verCarga: boolean;
  ocupada: boolean;
  onRol: (rol: RolAsignable) => void;
  onQuitar: () => void;
}) {
  return (
    <div className="space-y-5">
      <CabeceraFicha
        letra={inicial(nombreCorto(persona))}
        nombre={soyYo ? `${nombreCompleto(persona)} (tú)` : nombreCompleto(persona)}
        cargo={persona.cargo}
        detalle={persona.email ?? "Sin correo"}
      />
      <EscaleraRoles
        rol={persona.role}
        posibles={roles}
        inicial={inicial(nombreCorto(persona))}
        ocupada={ocupada}
        onElegir={onRol}
      />
      {persona.role === "owner" ? (
        <p className="text-tf-body text-muted-foreground">La propiedad no se quita: se traspasa a otra persona.</p>
      ) : null}
      <LoQueLleva pulso={pulso} userId={persona.user_id} />
      {verCarga ? (
        <p>
          <Link href="/direccion?vista=carga" className={ENLACE}>
            Ver su carga en Dirección
          </Link>
        </p>
      ) : null}
      {puedeQuitar ? (
        <Button variant="outline" className="h-11 w-full" disabled={ocupada} onClick={onQuitar}>
          Quitar del equipo
        </Button>
      ) : null}
    </div>
  );
}

function LoQueLleva({ pulso, userId }: { pulso: Pulso | null | undefined; userId: number }) {
  if (pulso === undefined) return <Skeleton className="h-16 w-full rounded-md" />;
  if (pulso === null)
    return <p className="text-tf-body text-muted-foreground">No se pudo leer qué ofertas lleva. Recarga para verlo.</p>;
  const { suyas, conTareas } = loQueLleva(pulso, userId);
  return (
    <div className="space-y-2">
      <h4 className="text-tf-body font-semibold">
        {suyas.length ? `Lleva ${ofertas(suyas.length)}` : "No lleva ninguna oferta"}
      </h4>
      {suyas.length > 0 ? (
        <ul className="space-y-1">
          {suyas.slice(0, A_LA_VISTA).map((oferta) => (
            <li key={oferta.pursuit_id}>
              <Link
                href={`/oportunidades/${oferta.pursuit_id}`}
                className="bg-muted hover:bg-accent text-tf-body flex items-center justify-between gap-3 rounded-md px-3 py-2 transition-colors"
              >
                <span className="min-w-0 truncate font-medium">{nombreOferta(oferta)}</span>
                <span className="tf-tnum flex-none">{cuandoCierra(oferta)}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
      {suyas.length > A_LA_VISTA ? (
        <p className="text-tf-meta text-muted-foreground">Y {formatNumber(suyas.length - A_LA_VISTA)} más.</p>
      ) : null}
      {conTareas.length > 0 ? (
        <p className="text-tf-body text-muted-foreground">
          Tiene tareas en {conTareas.length === 1 ? "otra oferta" : `otras ${formatNumber(conTareas.length)}`}.
        </p>
      ) : null}
    </div>
  );
}
