"use client";

/**
 * El análisis completo de una empresa: una sola ficha para toda la app.
 *
 * Abre como Competidores, con su titular y su mapa sobre el marco —aquí las provincias
 * son los organismos que le compran—, y debajo lo que lo explica. El periodo y el alcance
 * viajan en la URL (`useAlcanceEmpresa`).
 */

import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";

import { EnlaceIr, PanelError } from "@/components/console/panel";
import { panelDePestana, PanelTabs } from "@/components/console/panel-tabs";
import { CABECERA_MARCO, claseVistaMarco, MARCO, PESTANAS_MARCO } from "@/components/layout/marco";
import { usePerfilCompetidor } from "@/hooks/use-empresa-competencia";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { registrarEvento } from "@/lib/analytics";
import { useScopedHref } from "@/lib/filters";
import { cn } from "@/lib/utils";

import { useAlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";
import { nombreEmpresa } from "@/app/(dashboard)/competencia/_lib/nombre-empresa";
import { hrefCompetidores } from "@/app/(dashboard)/competencia/_lib/resumen-empresa";

import { CompanyBanda } from "./company-banda";
import { PerfilEsqueleto, ProfileSkeleton } from "./company-profile-esqueleto";

// Cada pestaña en su trozo: esta ruta va justa de presupuesto de First Load
// (`web/bundle-budget.json`). «Perfil» es la que se ve al entrar y se pide ya,
// a la vez que sus cifras; las otras dos, al abrirlas.
const cargarPerfil = () => import("./company-perfil").then((modulo) => modulo.CompanyPerfil);
const CompanyPerfil = dynamic(cargarPerfil, { loading: PerfilEsqueleto });
const pestanaCargando = () => <CompanyBanda titular={null} />;
const CompanyIdentidad = dynamic(() => import("./company-identidad").then((modulo) => modulo.CompanyIdentidad), {
  loading: pestanaCargando,
});
const CompanyContraMi = dynamic(() => import("./company-contra-mi").then((modulo) => modulo.CompanyContraMi), {
  loading: pestanaCargando,
});

/**
 * Pestañas del dossier. «Contra mí» (F3.2) es la única que habla de nosotros:
 * cruza las oportunidades presentadas del equipo con las adjudicaciones de
 * esta empresa. La clave del competidor es su id del maestro, que es lo primero
 * que prueba `empresa_key_sql` en el backend, y cruza también las del grupo,
 * como el perfil. «Identidad» es quién es la empresa en el maestro —NIF, alias,
 * UTE y, si la ficha suma varias, cuáles—, y no depende de ningún filtro.
 */
const PESTANAS = [
  { key: "perfil", label: "Perfil" },
  { key: "identidad", label: "Identidad" },
  { key: "contra_mi", label: "Contra mí" },
] as const;
type Pestana = (typeof PESTANAS)[number]["key"];

const ID_PESTANAS = "dossier-empresa";

interface CompanyProfileProps {
  empresaId: number;
  /** IDs adicionales del grupo cuando el competidor agrega varias identidades del maestro. */
  groupIds?: number[];
}

export function CompanyProfile({ empresaId, groupIds }: CompanyProfileProps) {
  // El dossier agrega la actividad de todo el grupo; el usuario nunca elige
  // cuál identidad abrir.
  const ids = useMemo(() => [...new Set([empresaId, ...(groupIds ?? [])])], [empresaId, groupIds]);
  const alcance = useAlcanceEmpresa(ids);
  const conAmbito = useScopedHref();
  const [pestana, setPestana] = useState<Pestana>("perfil");
  // Si falla, `CompanyPerfil` lo vuelve a pedir al pintarse.
  useEffect(() => void cargarPerfil().catch(() => undefined), []);

  const {
    data: profile,
    isLoading,
    isPlaceholderData,
    error,
    refetch,
  } = usePerfilCompetidor(empresaId, alcance.scopeQuery);
  useTituloPestana(profile?.empresa.nombre);

  if (isLoading) return <ProfileSkeleton />;

  if (error || !profile) {
    return (
      <div className="mx-auto max-w-2xl space-y-3 p-4">
        <h1 className="sr-only">Ficha de empresa</h1>
        <PanelError
          title="No se pudo abrir el perfil"
          error={error ?? undefined}
          message={error ? undefined : "La empresa no existe o ya no está disponible."}
          onRetry={error ? () => void refetch() : undefined}
        />
        <EnlaceIr href="/competencia?vista=competidores">Volver a competidores</EnlaceIr>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className={cn("flex-none", MARCO)}>
        <div className={CABECERA_MARCO}>
          <Link
            href={conAmbito(hrefCompetidores({ enfoque: alcance.pedidas, clave: alcance.clave }))}
            className="border-rail-line bg-rail-hover hover:border-rail-muted text-tf-body inline-flex h-11 min-w-11 flex-none items-center justify-center gap-1 rounded-xl border px-2.5 font-medium transition-colors md:h-10 md:pr-3.5"
          >
            <ChevronLeft className="size-4" aria-hidden="true" />
            <span className="max-md:sr-only">Competencia</span>
          </Link>
          <h1 className="font-display text-tf-title min-w-0 font-semibold max-md:flex-1 max-md:truncate">
            {nombreEmpresa(profile.empresa.nombre)}
          </h1>
          <PanelTabs
            label="Secciones del análisis"
            value={pestana}
            onChange={(siguiente) => {
              setPestana(siguiente);
              if (siguiente !== "perfil")
                registrarEvento("espacio_abierto", { espacio: "competencia", origen: "conmutador", vista: siguiente });
            }}
            idBase={ID_PESTANAS}
            tabs={[...PESTANAS]}
            className={cn(PESTANAS_MARCO, "flex-nowrap border-b-0")}
            clase={claseVistaMarco}
          />
        </div>
      </div>

      <div
        className="min-h-0 flex-1 overflow-y-auto focus-visible:outline-none"
        {...panelDePestana(ID_PESTANAS, pestana)}
      >
        {pestana === "contra_mi" ? (
          <CompanyContraMi empresaKey={String(empresaId)} empresaIds={ids} />
        ) : pestana === "identidad" ? (
          <CompanyIdentidad empresaIds={ids} />
        ) : (
          <CompanyPerfil
            empresaId={empresaId}
            ids={ids}
            profile={profile}
            alcance={alcance}
            desfasado={isPlaceholderData}
          />
        )}
      </div>
    </div>
  );
}
