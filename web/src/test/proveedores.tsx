/**
 * `wrapper` de Testing Library con lo que monta `components/providers.tsx` y
 * casi toda pantalla necesita: la caché de consultas (sin reintentos) y los tooltips.
 */
import * as React from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { crearQueryClientDePrueba } from "./query-client";

export function conProveedores(client = crearQueryClientDePrueba()) {
  return function Proveedores({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={client}>
        <TooltipProvider>{children}</TooltipProvider>
      </QueryClientProvider>
    );
  };
}
