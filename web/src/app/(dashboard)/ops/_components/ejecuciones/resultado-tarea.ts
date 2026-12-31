import type { BadgeProps } from "@/components/ui/badge";
import type { Tarea } from "../../_hooks/use-tareas";

/** Cómo acabó una ejecución de GitHub, en palabras y con su tono. */
export const RESULTADO: Record<NonNullable<Tarea["resultado"]>, { texto: string; variant: BadgeProps["variant"] }> = {
  bien: { texto: "Bien", variant: "success" },
  fallo: { texto: "Falló", variant: "destructive" },
  cancelada: { texto: "Cancelada", variant: "neutral" },
  omitida: { texto: "No tocaba", variant: "neutral" },
};
