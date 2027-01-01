"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { ProfileSkeleton } from "@/components/competitors/company-profile-esqueleto";
import { EspacioMarcoEsqueleto, VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { CUERPO_ESPACIO, VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { EmpresasEsqueleto } from "./_components/empresas-esqueleto";

/**
 * Esqueleto de ruta de Competencia.
 *
 * Es de cliente porque este `loading.tsx` envuelve también la ficha de empresa
 * (`/competencia/empresa/[empresaId]`), y el prefetch de un enlace desde otro
 * espacio —el adjudicatario de una cuenta, un socio de UTE— se para aquí. Con
 * el marco de pestañas para todo, abrir una empresa enseñaría el espacio antes
 * que la ficha. Por eso mira la ruta: la del espacio pinta su marco con la
 * vista, y cualquier hija la forma de la ficha, la misma que pinta
 * `CompanyProfile` mientras llega su dato.
 *
 * Y mira la vista: Competidores abre con su banda, Empresas y Revisión van a
 * sangre con la columna del maestro, y UTE lleva el relleno del cuerpo.
 */
export default function CompetenciaLoading() {
  const pathname = usePathname();
  const vista = useSearchParams()?.get("vista");
  if (pathname !== "/competencia") return <ProfileSkeleton />;
  return (
    <EspacioMarcoEsqueleto spaceKey="competencia">
      {vista === "empresas" || vista === "revision" ? (
        <EmpresasEsqueleto />
      ) : vista === "utes" ? (
        <div className={CUERPO_ESPACIO}>
          <VistaEsqueleto />
        </div>
      ) : (
        <VistaMarcoEsqueleto />
      )}
    </EspacioMarcoEsqueleto>
  );
}
