"use client";

import { Button } from "@/components/ui/button";
import type { ReviewItem } from "../_hooks/use-review-queue";

/** Por qué decidió la regla: los nombres son los de `services/empresas_dudosas.py`. */
const MOTIVOS: Record<string, string> = {
  mismo_nif: "Mismo NIF",
  nif_compatible: "El NIF coincide en lo visible",
  misma_sociedad: "Mismo nombre de sociedad",
  sin_nif: "Mismo nombre, falta un NIF",
  nif_distinto: "Los dos NIF son distintos",
  nif_incompatible: "El NIF no coincide",
  nombre_distinto: "Nombre parecido, no igual",
  mezcla_sin_separar: "La otra ficha mezcla empresas",
};

/** Qué decidió la regla y por qué, con el botón que lo cambia por lo contrario. */
export function DecisionAutomatica({
  item,
  onDecidir,
}: {
  item: ReviewItem;
  onDecidir: (ids: number[], accept: boolean, descripcion: string) => void;
}) {
  const unida = item.status === "accepted";
  return (
    <>
      <div className="min-w-0">
        <div className="text-tf-body text-foreground font-medium">{unida ? "Unida" : "Separada"}</div>
        <div className="text-tf-meta text-muted-foreground mt-0.5 truncate">
          {MOTIVOS[item.regla ?? ""] ?? "Sin motivo guardado"}
        </div>
      </div>
      <div className="flex justify-end">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() =>
            onDecidir(
              [item.id],
              !unida,
              unida ? `Separada de «${item.candidato_nombre ?? "—"}»` : `Unida a «${item.candidato_nombre ?? "—"}»`,
            )
          }
        >
          {unida ? "Separar" : "Unir"}
        </Button>
      </div>
    </>
  );
}
