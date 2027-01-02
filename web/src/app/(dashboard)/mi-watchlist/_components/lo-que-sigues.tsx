"use client";

import { ArrowRightLeft } from "lucide-react";
import { Aviso } from "@/components/console/aviso";
import { idsVista } from "@/components/layout/space-shell";
import { Button } from "@/components/ui/button";
import { useDesdeUltimaVisita } from "../_hooks/use-desde-ultima-visita";
import { cuantosCambios, deQuienSon } from "../_lib/vigilancia";

/** En Vigilancia, que hay cambios en Favoritos. Sin ninguno no sale: allí se dice desde cuándo. */
export function LoQueSigues({ onVer }: { onVer: () => void }) {
  const { data } = useDesdeUltimaVisita();
  if (!data?.items?.length) return null;
  return (
    <Aviso
      icon={ArrowRightLeft}
      action={
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            // El botón se va con la pestaña: el foco pasa a la que se abre.
            document.getElementById(idsVista("mi-watchlist", "favoritos").tab)?.focus();
            onVer();
          }}
        >
          {data.items.length === 1 ? "Ver el cambio" : "Ver los cambios"}
        </Button>
      }
    >
      {cuantosCambios(data.items.length, data.desde, deQuienSon(data.items, " en lo que sigues"))}
    </Aviso>
  );
}
