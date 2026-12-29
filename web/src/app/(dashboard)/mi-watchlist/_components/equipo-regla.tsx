"use client";

import { Button } from "@/components/ui/button";
import { useEquipoRegla } from "../_hooks/use-reglas-de-la-organizacion";
import type { ApiRule } from "../_hooks/watchlist-rule-types";

export function EquipoRegla({
  rule,
  organizationId,
  onVisibility,
}: {
  rule: ApiRule;
  organizationId: number;
  onVisibility: (visibility: ApiRule["visibility"]) => void;
}) {
  const { actualizar, puedeEscribir } = useEquipoRegla(rule.id, organizationId);
  const equipo = rule.equipo;
  if (!equipo) {
    return puedeEscribir && rule.visibility === "private" ? (
      <Button variant="outline" className="mt-3" size="sm" onClick={() => onVisibility("organization")}>
        Compartir con el equipo
      </Button>
    ) : null;
  }
  const { responsable_id: responsable, soy_responsable: meToca, ultimo_aviso: aviso } = equipo;
  const nombre = meToca ? "Tú" : equipo.responsable_nombre || `Miembro ${responsable}`;
  return (
    <div className="text-tf-meta mt-3 space-y-2 border-t pt-3">
      {equipo.propia ? (
        <p>Compartida con el equipo. Al hacerla privada se cancelan las suscripciones.</p>
      ) : equipo.suscrita ? (
        <p>{equipo.solo_urgentes ? "Campana: solo cierres próximos." : "Campana: todas las coincidencias."}</p>
      ) : (
        <p>Sin avisos. Puedes recibir en la campana todas las novedades o solo las que cierran en 7 días o menos.</p>
      )}
      <p aria-live="polite">
        {responsable == null ? "Sin responsable" : `Responsable: ${nombre}`}
        {aviso != null && (equipo.revisada ? " · Revisión confirmada" : " · Pendiente de revisión")}
      </p>
      {puedeEscribir && (
        <fieldset disabled={actualizar.isPending} className="flex flex-wrap gap-1.5" aria-label="Alerta de equipo">
          {equipo.propia ? (
            <Button variant="outline" size="sm" onClick={() => onVisibility("private")}>
              Hacer privada
            </Button>
          ) : equipo.suscrita ? (
            <>
              <Button variant="outline" size="sm" onClick={() => actualizar.mutate({ accion: "baja" })}>
                Darme de baja
              </Button>
              <Button
                variant="ghost"
                size="sm"
                aria-pressed={equipo.escalado}
                onClick={() => actualizar.mutate({ accion: equipo.escalado ? "no_escalar" : "escalar" })}
              >
                {equipo.escalado
                  ? "Quitar aviso de revisión"
                  : "Avisarme tras 24 h sin revisión o antes si cierra pronto"}
              </Button>
            </>
          ) : (
            <>
              <Button variant="outline" size="sm" onClick={() => actualizar.mutate({ accion: "suscribir" })}>
                Suscribirme
              </Button>
              <Button variant="ghost" size="sm" onClick={() => actualizar.mutate({ accion: "urgentes" })}>
                Solo urgentes
              </Button>
            </>
          )}
          {(equipo.propia || equipo.suscrita) && (responsable == null || meToca) && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => actualizar.mutate({ accion: meToca ? "soltar" : "asumir" })}
            >
              {meToca ? "Dejar la revisión" : "Me encargo"}
            </Button>
          )}
          {meToca && aviso != null && !equipo.revisada && (
            <Button size="sm" onClick={() => actualizar.mutate({ accion: "revisar", ultimo_aviso: aviso })}>
              Confirmar revisión
            </Button>
          )}
        </fieldset>
      )}
    </div>
  );
}
