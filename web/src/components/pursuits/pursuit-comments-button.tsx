"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { MessageSquare } from "lucide-react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";

// El hilo entero (panel lateral, mensajes y cuadro de escritura) llega al
// acercarse o al abrirlo: en el tablero cada tarjeta lo tiene cerrado.
const cargarPanel = () =>
  import("@/components/pursuits/pursuit-comments").then((modulo) => modulo.PursuitCommentsSheet);
const PursuitCommentsSheet = dynamic(cargarPanel);
const adelantar = () => void cargarPanel().catch(() => {});

/** Botón de la tarjeta del tablero: cuenta el hilo y lo abre en el panel lateral. */
export function PursuitCommentsButton({ pursuit }: { pursuit: Pursuit }) {
  const [commentsOpen, setCommentsOpen] = React.useState(false);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const count = pursuit.comments_count ?? 0;
  const label = count === 0 ? "Comentar" : count === 1 ? "1 comentario" : `${count} comentarios`;

  const handleOpenChange = React.useCallback((nextOpen: boolean) => {
    setCommentsOpen(nextOpen);
    if (!nextOpen) {
      queueMicrotask(() => triggerRef.current?.focus());
    }
  }, []);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onPointerEnter={adelantar}
        onFocus={adelantar}
        onClick={() => setCommentsOpen(true)}
        aria-label={`Abrir la conversación del equipo (${label})`}
        className={cn(
          "tf-pressable diana-tactil text-tf-meta hover:bg-muted hover:text-foreground inline-flex h-6 min-w-6 items-center justify-center gap-1 rounded-md px-1 font-medium",
          count > 0 ? "text-foreground" : "text-muted-foreground",
        )}
      >
        <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
        {count > 0 && <span className="tf-tnum">{count}</span>}
      </button>
      {/* Sólo montado cuando el usuario lo abre: evita montar cientos de
          árboles Radix Dialog cerrados en el tablero Kanban. */}
      {commentsOpen && <PursuitCommentsSheet pursuit={pursuit} open={commentsOpen} onOpenChange={handleOpenChange} />}
    </>
  );
}
