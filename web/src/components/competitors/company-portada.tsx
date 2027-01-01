"use client";

/** Lo primero del análisis: de qué depende lo que gana, el periodo, su mapa de compradores y sus cifras. */

import * as React from "react";

import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { SeguirBoton } from "@/components/seguir-boton";
import { useSaltoAlPerfil } from "@/lib/llevar-a";
import { nombreCortoOrgano } from "@/lib/organo";
import { nombreCortoTecnologia } from "@/lib/tecnologias";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";

import { Desplegable } from "@/app/(dashboard)/competencia/_components/competidores/controles-marco";
import type { AlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";
import { titularDe } from "@/app/(dashboard)/competencia/_lib/analisis";
import { nombreEmpresa } from "@/app/(dashboard)/competencia/_lib/nombre-empresa";
import { RESUMEN_DEBAJO } from "@/app/(dashboard)/competencia/_lib/resumen-empresa";

import { CompanyMapa, PieDelMapa } from "./company-mapa";
import type { CompanyProfileData } from "./company-profile-types";
import { CompanyTarjeta, ID_TARJETA } from "./company-tarjeta";

const TODOS = "*";

export function CompanyPortada({
  empresaId,
  ids,
  profile,
  alcance,
  desfasado,
  onVerContratosDe,
}: {
  empresaId: number;
  ids: readonly number[];
  profile: CompanyProfileData;
  alcance: AlcanceEmpresa;
  /** Las cifras son todavía las del periodo anterior. */
  desfasado: boolean;
  onVerContratosDe: (organo: string) => void;
}) {
  const organos = React.useMemo(
    () => (profile.organos_principales ?? []).filter((o) => o.importe > 0),
    [profile.organos_principales],
  );
  const [pulsado, setPulsado] = React.useState<string | null>(null);
  // Otro periodo puede dejar fuera al que estaba elegido.
  const organo = organos.find((o) => o.label === pulsado);
  const irALaTarjeta = useSaltoAlPerfil(ID_TARJETA, true);
  const [primera, segunda] = titularDe(profile, alcance.periodo.en, nombreCortoOrgano);
  const sinActividad = profile.totales.contratos === 0;

  const elegir = (nombre: string) => {
    setPulsado(nombre);
    // En ancho la tarjeta está al lado del mapa; en estrecho, debajo y fuera de la vista.
    if (window.matchMedia(RESUMEN_DEBAJO).matches) irALaTarjeta({ siNoSeVe: true });
  };

  return (
    <section
      aria-label="De un vistazo"
      aria-busy={desfasado}
      className={cn("bg-rail flex-none gap-5", !sinActividad && "xl:grid xl:grid-cols-[minmax(0,1fr)_24.25rem]")}
    >
      <div className={cn(MARCO, "min-w-0 px-4 pt-3 pb-5 md:px-6 xl:pr-0")}>
        <div aria-live="polite" className={cn("transition-opacity duration-150", desfasado && "opacity-60")}>
          <FraseBanda primera={primera} segunda={segunda} espera />
        </div>
        <p className="text-tf-body text-rail-muted mt-2">{quienEs(profile)}</p>
        <div className="mt-3.5 flex flex-wrap items-center gap-2">
          <Desplegable
            etiqueta="Periodo"
            opciones={alcance.opciones}
            valor={alcance.clave}
            onCambiar={alcance.elegir}
          />
          {/* Al mapa no se llega entero con el teclado: las islas y las provincias sin nombre se eligen aquí. */}
          {organos.length > 1 ? (
            <Desplegable
              etiqueta="Organismo"
              opciones={[
                { value: TODOS, label: "Todos los organismos" },
                ...organos.map((o) => ({
                  value: o.label,
                  label: `${nombreCortoOrgano(o.label)}, ${formatCompactCurrency(o.importe)}`,
                })),
              ]}
              valor={organo?.label ?? TODOS}
              onCambiar={(nombre) => (nombre === TODOS ? setPulsado(null) : elegir(nombre))}
            />
          ) : null}
          {/* El control único de ADR-031 §C; sigue el grupo de identidades. */}
          <SeguirBoton
            targetType="empresa"
            targetId={String(empresaId)}
            equivalentes={ids.map(String)}
            icono="ojo"
            nombreAccesible="visible"
            textos={{ seguir: "Vigilar", siguiendo: "Vigilada" }}
            clases={{
              base: "border-rail-line hover:border-rail-muted text-tf-body inline-flex h-11 cursor-pointer items-center gap-2 rounded-xl border px-3.5 font-medium transition-colors disabled:cursor-default disabled:opacity-60 md:h-10",
              activo: "bg-rail-line",
              inactivo: "bg-rail-hover",
            }}
          />
        </div>
        {alcance.historico || alcance.filtrado ? (
          <p className="text-tf-body mt-2.5">
            {alcance.historico
              ? // La barra de ámbito sigue mostrando sus filtros, y esta ficha los ignora.
                "Toda la actividad de la empresa, sin los filtros del ámbito ni fechas."
              : alcance.enfoque.length
                ? `${fraseEnfoque(alcance.enfoque)}${alcance.conAmbito ? ", dentro de los filtros de tu ámbito" : ""}. `
                : "Solo cuenta lo que entra en los filtros de tu ámbito."}
            {alcance.enfoque.length ? (
              <button
                type="button"
                onClick={alcance.quitarEnfoque}
                className="decoration-rail-muted hover:decoration-rail-foreground cursor-pointer py-3 font-medium underline underline-offset-4 md:py-0"
              >
                Ver todas
              </button>
            ) : null}
          </p>
        ) : null}
        {sinActividad ? null : (
          <div className={cn("mt-3 transition-opacity duration-150", desfasado && "opacity-60")}>
            {organos.length ? (
              <>
                <div className="max-md:-mx-2">
                  <CompanyMapa organos={organos} elegido={organo?.label} onPulsar={elegir} />
                </div>
                <PieDelMapa elegibles={organos.length} organos={profile.totales.organos} />
              </>
            ) : (
              <p className="text-tf-body text-rail-muted">
                Ninguno de sus contratos publica el importe o el organismo.
              </p>
            )}
          </div>
        )}
      </div>
      {sinActividad ? null : (
        <div className={cn("px-3 pb-5 transition-opacity duration-150 md:px-6 xl:pl-0", desfasado && "opacity-60")}>
          <CompanyTarjeta
            empresaId={empresaId}
            profile={profile}
            alcance={alcance}
            organo={organo}
            onVolver={() => {
              setPulsado(null);
              // El botón que tenía el foco se va con la tarjeta del organismo.
              requestAnimationFrame(() => document.getElementById(ID_TARJETA)?.focus({ preventScroll: true }));
            }}
            onVerTodos={onVerContratosDe}
          />
        </div>
      )}
    </section>
  );
}

const LISTA_Y = new Intl.ListFormat("es");

/** Qué tecnologías cuentan, si se viene de mirar unas en Competidores. Con muchas, cuántas. */
const fraseEnfoque = (tecnologias: readonly string[]) =>
  tecnologias.length > 4
    ? `Solo cuentan las ${tecnologias.length} tecnologías que mirabas en Competencia`
    : `Solo cuenta lo de ${LISTA_Y.format(tecnologias.map(nombreCortoTecnologia))}, lo que mirabas en Competencia`;

/** Quién es, para no confundirla con otra de nombre parecido. */
function quienEs({ empresa, actividad_historica: historia }: CompanyProfileData): string {
  const desde = historia.primera_adjudicacion?.slice(0, 4);
  return [
    empresa.nombre === nombreEmpresa(empresa.nombre) ? null : empresa.nombre,
    empresa.nif ? `NIF ${empresa.nif}` : null,
    empresa.es_ute ? "UTE" : null,
    empresa.grupo ? `Grupo ${empresa.grupo}` : null,
    historia.contratos
      ? `${historia.contratos === 1 ? "1 contrato" : `${formatNumber(historia.contratos)} contratos`}${desde ? ` desde ${desde}` : " en total"}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
}
