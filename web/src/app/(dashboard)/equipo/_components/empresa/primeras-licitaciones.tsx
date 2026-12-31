"use client";

import dynamic from "next/dynamic";
import { Skeleton } from "@/components/ui/skeleton";
import { usePursuits } from "@/hooks/use-pursuits";

// Aparte: solo lo ve quien aún no tiene oportunidades. El hueco, con el alto del formulario.
const Descubrir = dynamic(() => import("../descubrir"), { loading: () => <Skeleton className="h-15 w-full" /> });

const TITULO = "encuentra-licitaciones-titulo";

/** Buscar la primera licitación por la empresa o por criterios, mientras no hay ninguna oportunidad (CU-34). */
export function PrimerasLicitaciones({ canManage, children }: { canManage: boolean; children?: React.ReactNode }) {
  if (usePursuits().data?.total !== 0) return null;
  return (
    // El `id` no espera al buscador, que se descarga aparte: el primer paso del Resumen salta aquí.
    <div
      id="encuentra-licitaciones"
      role="group"
      aria-labelledby={TITULO}
      tabIndex={-1}
      className="space-y-4 px-4 pt-8 outline-none md:px-7"
    >
      <h2 id={TITULO} className="font-display text-tf-title md:text-tf-display font-semibold">
        Encuentra licitaciones para tu empresa
      </h2>
      {children}
      <Descubrir canManage={canManage} />
    </div>
  );
}
