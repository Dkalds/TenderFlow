"use client";

/** La banda con la que abren Identidad y Contra mí: su titular y, debajo, sus controles. */

import type { ReactNode } from "react";

import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Las mismas líneas que el titular, mientras llega. */
export function TitularCargando() {
  return (
    <div className="space-y-2">
      <Skeleton className="h-10 w-96 max-w-full rounded-md" />
      <Skeleton className="h-10 w-80 max-w-full rounded-md" />
    </div>
  );
}

export function CompanyBanda({
  titular,
  children,
}: {
  /** `null` mientras no se sabe. */
  titular: readonly [string, string | null] | null;
  children?: ReactNode;
}) {
  return (
    <div className={cn(MARCO, "space-y-4 px-4 pt-3 pb-6 md:px-6")}>
      <div aria-live="polite">
        {titular ? <FraseBanda primera={titular[0]} segunda={titular[1]} espera /> : <TitularCargando />}
      </div>
      {children}
    </div>
  );
}
