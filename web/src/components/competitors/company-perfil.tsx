"use client";

/**
 * La pestaña «Perfil»: la portada con su mapa de compradores y, debajo, lo que la explica.
 *
 * En su propio trozo (`next/dynamic` en `CompanyProfile`): el mapa y la tabla de contratos
 * pesan, y no hacen falta hasta que llegan las cifras.
 */

import { useState } from "react";

import { PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { llevarA } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";

import { PAPEL } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import type { AlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";
import { tituloContratos } from "@/app/(dashboard)/competencia/_lib/analisis";

import { CompanyActas } from "./company-actas";
import { CompanyAwards } from "./company-awards";
import { CompanyPortada } from "./company-portada";
import type { CompanyProfileData } from "./company-profile-types";
import { Cambios, Comunidades, Cortes, Trabajos } from "./company-secciones";
import { CompanyUteParticipations } from "./company-ute-participations";
import { CompanyVencimientos } from "./company-vencimientos";
import { CompanyYearTrend } from "./company-year-trend";

const ID_CONTRATOS = "contratos-empresa";

export function CompanyPerfil({
  empresaId,
  ids,
  profile,
  alcance,
  desfasado,
}: {
  empresaId: number;
  ids: readonly number[];
  profile: CompanyProfileData;
  alcance: AlcanceEmpresa;
  /** Las cifras son todavía las del periodo anterior. */
  desfasado: boolean;
}) {
  const [organo, setOrgano] = useState("");
  const { empresa, totales } = profile;
  const participaciones = (
    <CompanyUteParticipations participations={profile.participaciones_ute ?? []} companyName={empresa.nombre} />
  );

  return (
    <>
      <CompanyPortada
        empresaId={empresaId}
        ids={ids}
        profile={profile}
        alcance={alcance}
        desfasado={desfasado}
        onVerContratosDe={(nombre) => {
          setOrgano(nombre);
          llevarA(ID_CONTRATOS);
        }}
      />
      <div
        aria-busy={desfasado}
        className={cn("space-y-11 px-4 pt-9 pb-14 transition-opacity duration-150 md:px-6", desfasado && "opacity-60")}
      >
        {totales.contratos === 0 ? (
          // Un miembro que solo ha ganado a través de UTEs tiene 0
          // adjudicaciones propias: sin esta rama su participación quedaría
          // igual de invisible que antes de exponerla.
          <>
            <div className={PAPEL}>
              {alcance.historico ? (
                <PanelEmpty
                  title="Sin adjudicaciones propias"
                  hint="La empresa está en el maestro, pero no ha ganado nada a su nombre. Si ha ganado en UTE, aparece debajo."
                />
              ) : (
                <PanelEmpty
                  title="Sin adjudicaciones dentro de este ámbito"
                  hint="La empresa existe, pero no tiene actividad que cumpla el periodo y los filtros seleccionados."
                  action={
                    <Button variant="outline" size="sm" onClick={() => alcance.elegir("historico")}>
                      Ver todo el histórico
                    </Button>
                  }
                />
              )}
            </div>
            {participaciones}
          </>
        ) : (
          <>
            <div className="grid items-start gap-x-5 gap-y-11 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
              <CompanyYearTrend rows={profile.evolucion_anual ?? []} />
              <Comunidades profile={profile} />
            </div>
            <div id={ID_CONTRATOS} tabIndex={-1} className="outline-none">
              <CompanyAwards
                empresaId={empresaId}
                scopeQuery={alcance.scopeQuery}
                titulo={tituloContratos(totales.contratos, alcance.periodo.de)}
                organo={organo}
                onOrgano={setOrgano}
              />
            </div>
            {/* Columnas de texto y no rejilla: cuáles salen y cuánto miden cambia con la
                empresa, y así las dos columnas acaban a la misma altura. */}
            <div className="gap-x-5 *:break-inside-avoid *:not-last:mb-11 xl:columns-2">
              <CompanyVencimientos ids={ids} alcance={alcance} />
              {participaciones}
              <Trabajos profile={profile} />
              <Cambios profile={profile} />
              <CompanyActas acta={profile.puntuaciones_acta} />
            </div>
            <Cortes profile={profile} />
          </>
        )}
      </div>
    </>
  );
}
