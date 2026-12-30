"use client";

import dynamic from "next/dynamic";
import { useEffect, useReducer, useState } from "react";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import type { RadarTender } from "@/hooks/use-radar";
import { estaCerrada, estadoLabel } from "@/lib/estados";
import { riesgoLabel } from "@/lib/riesgos";

const Contraste = dynamic(() => import("./radar-contraste"), {
  loading: () => <p role="status">Consultando requisitos y agenda…</p>,
});

/**
 * Orienta la lectura de la señal, sin recalcular el score ni asumir solvencia.
 * `generica` marca las que valen para casi cualquier señal: se dicen en el
 * inspector y no en cada fila.
 */
export function accionRadar(
  tender: RadarTender,
  dias: number | null,
  plazo = dias === 0 ? plazoVisual(tender.fecha_limite) : null,
): { accion: string; motivo: string; generica?: true } {
  const riesgos = tender.risk_flags ?? [];
  if (estaCerrada(tender.estado) || tender.estado === "EV") {
    return { accion: "Consultar el resultado", motivo: `Estado: ${estadoLabel(tender.estado)}.` };
  }
  if (dias === null) {
    return { accion: "Confirmar el plazo", motivo: "Falta una fecha de cierre válida en el anuncio." };
  }
  if (dias < 0) {
    return { accion: "Comprobar prórrogas", motivo: "Ya pasó la fecha de cierre publicada." };
  }
  if (dias === 0) {
    if (plazo?.hora) {
      const hora = `${plazo.hora} (hora peninsular)`;
      return plazo.banda === "pasado"
        ? { accion: "Comprobar prórrogas", motivo: `El plazo cerró hoy a las ${hora}.` }
        : { accion: "Revisar disponibilidad", motivo: `El plazo cierra hoy a las ${hora}.` };
    }
    return {
      accion: "Confirmar la hora de cierre",
      motivo: "La fecha límite es hoy. Comprueba si aún admite ofertas.",
    };
  }
  if (riesgos.includes("fuera_de_rango")) {
    return { accion: "Revisar el presupuesto", motivo: "El importe queda fuera del rango de tu perfil." };
  }
  if (riesgos.includes("organo_anula_frecuente")) {
    return { accion: "Revisar el historial del órgano", motivo: "El score avisa de anulaciones frecuentes." };
  }
  if (dias <= 5) {
    return {
      accion: "Revisar disponibilidad",
      motivo: "El cierre está a cinco días o menos. Contrasta la agenda del equipo.",
    };
  }
  if (riesgos.length) {
    return { accion: "Revisar los avisos", motivo: riesgos.map(riesgoLabel).join(" · "), generica: true };
  }
  if (tender.band === "Caliente" || tender.band === "Atractiva") {
    return {
      accion: "Revisar requisitos",
      motivo: `Banda ${tender.band}. El score no acredita que cumplas el pliego.`,
      generica: true,
    };
  }
  return {
    accion: "Revisar el encaje",
    motivo: "Contrasta el objeto del contrato con lo que ofrece tu equipo.",
    generica: true,
  };
}

export function RadarDecision({ tender }: { tender: RadarTender }) {
  const [contrastar, setContrastar] = useState(false);
  const [, actualizar] = useReducer((n: number) => n + 1, 0);
  const plazo = plazoVisual(tender.fecha_limite);
  const { accion, motivo } = accionRadar(tender, plazo?.dias ?? null, plazo);
  const cerrada = estaCerrada(tender.estado) || tender.estado === "EV" || plazo?.banda === "pasado";
  const cierre = !cerrada && plazo?.hora && plazo.dias <= 1 ? tender.fecha_limite : null;
  useEffect(() => {
    if (!cierre) return;
    const timer = window.setTimeout(actualizar, Date.parse(cierre) - Date.now());
    return () => window.clearTimeout(timer);
  }, [cierre]);
  return (
    <div className="text-tf-meta space-y-3">
      <p className="text-tf-body text-pretty">
        <strong className="font-semibold">{accion}.</strong> {motivo}
      </p>
      {!cerrada && (
        <Button size="sm" variant="outline" aria-expanded={contrastar} onClick={() => setContrastar(!contrastar)}>
          {contrastar ? "Ocultar contraste" : "Contrastar capacidad y agenda"}
        </Button>
      )}
      {!cerrada && contrastar && <Contraste tender={tender} />}
    </div>
  );
}
