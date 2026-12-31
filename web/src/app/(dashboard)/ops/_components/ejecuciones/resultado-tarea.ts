import type { BadgeProps } from "@/components/ui/badge";
import type { Tarea } from "../../_hooks/use-tareas";

type Resultado = NonNullable<Tarea["resultado"]>;

/** Cómo acabó una ejecución de GitHub, en palabras y con su tono. */
export const RESULTADO: Record<Resultado, { texto: string; variant: BadgeProps["variant"] }> = {
  bien: { texto: "Bien", variant: "success" },
  fallo: { texto: "Falló", variant: "destructive" },
  cancelada: { texto: "Cancelada", variant: "neutral" },
  omitida: { texto: "Omitida", variant: "neutral" },
};

/** El de una tarea: en algunas, acabar en rojo no significa que fallara. */
export function resultadoDe(tarea: Tarea, resultado: Resultado) {
  const { texto, variant } = RESULTADO[resultado];
  return { texto: (resultado === "fallo" && tarea.texto_si_falla) || texto, variant };
}
