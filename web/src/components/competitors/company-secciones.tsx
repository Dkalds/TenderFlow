"use client";

/** Debajo del mapa: cómo va por años, dónde gana, en qué y en qué concursos. */

import { Pista } from "@/components/ui/pista";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber, formatPercent } from "@/lib/utils";

import { PAPEL, Seccion } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import { tituloComunidades, tituloCortes } from "@/app/(dashboard)/competencia/_lib/analisis";
import { sumaPublicada } from "@/app/(dashboard)/competencia/_lib/resumen-empresa";

import { CompanyCortes } from "./company-cortes";
import { type CompanyBreakdown, type CompanyProfileData, cpvFamilyLabel } from "./company-profile-types";

const FILAS = 8;

/** Una lista por importe, de más a menos, con su barra. */
function Barras({
  etiqueta,
  partes,
  nombre,
  vacio,
}: {
  etiqueta: string;
  partes: readonly CompanyBreakdown[];
  nombre: (parte: CompanyBreakdown) => string;
  vacio: string;
}) {
  const mayor = Math.max(0, ...partes.map((p) => p.importe));
  return (
    <div className={cn(PAPEL, "px-5 py-3.5")}>
      {partes.length ? (
        <ul aria-label={etiqueta} className="tf-tnum">
          {partes.slice(0, FILAS).map((parte) => (
            <li
              key={parte.label}
              className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_4.75rem] items-center gap-x-3 py-1.5 md:grid-cols-[minmax(0,10.5rem)_minmax(0,1fr)_5.5rem_6rem]"
            >
              <Pista contenido={`${nombre(parte)}: el ${formatPercent(parte.cuota_empresa_pct, 0)} de su importe`}>
                <span className="line-clamp-2">
                  {nombre(parte)}
                  <span className="text-tf-meta text-muted-foreground block md:hidden">{contratosDe(parte)}</span>
                </span>
              </Pista>
              <span aria-hidden="true">
                <span
                  ref={medidas({ width: mayor ? `${Math.max((parte.importe / mayor) * 100, 0.6)}%` : "0%" })}
                  className="bg-primary block h-2.5 rounded-r-sm"
                />
              </span>
              <span className="text-right font-medium whitespace-nowrap">{sumaPublicada(parte.importe)}</span>
              <span className="text-tf-meta text-muted-foreground text-right whitespace-nowrap max-md:hidden">
                {contratosDe(parte)}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-tf-body text-muted-foreground py-6 text-center">{vacio}</p>
      )}
      {partes.length > FILAS ? (
        <p className="text-tf-meta text-muted-foreground mt-2">Los {FILAS} mayores por importe.</p>
      ) : null}
    </div>
  );
}

const contratosDe = ({ contratos }: CompanyBreakdown) =>
  contratos === 1 ? "1 contrato" : `${formatNumber(contratos)} contratos`;

export function Comunidades({ profile }: { profile: CompanyProfileData }) {
  const partes = profile.por_ccaa ?? [];
  return (
    <Seccion titulo={tituloComunidades(partes)}>
      <Barras
        etiqueta="Importe por comunidad"
        partes={partes}
        nombre={(p) => p.label}
        vacio="Ninguno de sus contratos dice su comunidad."
      />
    </Seccion>
  );
}

export function Trabajos({ profile }: { profile: CompanyProfileData }) {
  return (
    <Seccion titulo="En qué trabaja">
      <Barras
        etiqueta="Importe por tipo de trabajo"
        partes={profile.por_cpv ?? []}
        nombre={(p) => cpvFamilyLabel(p.codigo)}
        vacio="Ninguno de sus contratos trae su código CPV."
      />
    </Seccion>
  );
}

export function Cortes({ profile }: { profile: CompanyProfileData }) {
  const { por_procedimiento: procedimientos = [], por_tramo_importe: tramos = [], corte_min_n: minimo = 5 } = profile;
  if (!procedimientos.length && !tramos.length) return null;
  return (
    <Seccion
      titulo={tituloCortes(procedimientos)}
      nota={`La baja media sale con ${minimo} contratos o más en cada fila.`}
    >
      <div className={PAPEL}>
        <CompanyCortes porProcedimiento={procedimientos} porTramo={tramos} minimo={minimo} />
      </div>
    </Seccion>
  );
}

/** El tono es información, así que se queda. */
const PUNTO: Record<string, string> = {
  positive: "bg-success",
  warning: "bg-warning",
  negative: "bg-destructive",
};

export function Cambios({ profile }: { profile: CompanyProfileData }) {
  const movimientos = (profile.movimientos ?? []).slice(0, 4);
  if (!movimientos.length) return null;
  return (
    <Seccion titulo="Cambios relevantes">
      <ul className={cn(PAPEL, "divide-divider divide-y px-5 py-1")}>
        {movimientos.map((m) => (
          <li key={`${m.kind}-${m.title}`} className="flex gap-3 py-3">
            <span
              aria-hidden="true"
              className={cn("mt-1.5 size-2 flex-none rounded-full", PUNTO[m.tone] ?? "bg-muted-foreground/40")}
            />
            <div className="min-w-0">
              <p className="font-medium">{m.title}</p>
              <p className="text-tf-body text-muted-foreground mt-0.5">{m.detail}</p>
            </div>
          </li>
        ))}
      </ul>
    </Seccion>
  );
}
