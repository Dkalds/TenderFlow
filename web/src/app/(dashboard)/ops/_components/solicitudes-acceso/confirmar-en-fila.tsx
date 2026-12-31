import { useEffect, useId, useRef } from "react";
import { Button } from "@/components/ui/button";

/** El segundo paso de una acción, en su mismo sitio: qué va a pasar y a quién. */
export function ConfirmarEnFila({
  aviso,
  boton,
  ocupado,
  onConfirmar,
  onCancelar,
}: {
  aviso: string;
  /** El verbo, en minúscula: «dar acceso». */
  boton: string;
  ocupado: boolean;
  onConfirmar: () => void;
  onCancelar: () => void;
}) {
  const id = useId();
  const cancelar = useRef<HTMLButtonElement>(null);
  // El botón que se pulsó ya no está: sin esto el foco se pierde y nada anuncia la pregunta.
  useEffect(() => cancelar.current?.focus(), []);
  return (
    <div role="group" aria-labelledby={id} className="flex flex-wrap items-center gap-1.5">
      <p id={id} className="text-tf-meta text-muted-foreground">
        {aviso}
      </p>
      {/* Va dentro de un `<form>`: sin `type`, un segundo Enter confirmaría solo. */}
      <div className="flex gap-1.5">
        <Button type="button" size="sm" disabled={ocupado} onClick={onConfirmar}>
          Sí, {boton}
        </Button>
        <Button ref={cancelar} type="button" size="sm" variant="ghost" disabled={ocupado} onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
    </div>
  );
}
