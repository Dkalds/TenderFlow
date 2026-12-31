"use client";

import { usePathname } from "next/navigation";

import { SpaceShellEsqueleto } from "@/components/layout/space-shell-esqueleto";

import { ListaEsqueleto } from "./_components/lista-esqueleto";
import { FichaOrganoEsqueleto } from "./ficha/_components/esqueleto";

/**
 * De cliente porque envuelve también la ficha: el prefetch de un enlace a
 * `/organos/ficha` se detiene en este `loading.tsx`, y tiene que pintar su forma.
 */
export default function OrganosLoading() {
  if (usePathname() !== "/organos") return <FichaOrganoEsqueleto />;
  return (
    <SpaceShellEsqueleto spaceKey="organos">
      <ListaEsqueleto alta />
    </SpaceShellEsqueleto>
  );
}
