"use client";

import * as React from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { EJEMPLOS } from "@/app/(dashboard)/detalle/_lib/en-plazo/ejemplos";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { NUMBER_SHORTCUTS } from "@/hooks/use-keyboard-shortcuts";
import { pideHistorico } from "@/lib/modo-licitaciones";
import { useUiStore } from "@/lib/ui-store";
import { Kbd } from "@/components/ui/kbd";

interface ShortcutRow {
  keys: string[];
  description: string;
}

const GENERAL_SHORTCUTS: ShortcutRow[] = [
  { keys: ["Ctrl", "K"], description: "Abrir la paleta de comandos" },
  { keys: ["/"], description: "Buscar en la página o, si no, en la paleta" },
  { keys: ["Esc"], description: "Cerrar el panel abierto" },
  { keys: ["?"], description: "Abrir esta ayuda" },
];

const LICITACIONES_SHORTCUTS: ShortcutRow[] = [
  { keys: ["J"], description: "Bajar a la siguiente" },
  { keys: ["K"], description: "Subir a la anterior" },
  { keys: ["⏎"], description: "Abrir la ficha" },
  { keys: ["S"], description: "Seguir; queda en Mi Watchlist" },
];
/** El histórico ordena por una columna y no deshace. */
const SOLO_EN_PLAZO: ShortcutRow[] = [
  { keys: ["Mayús", "clic"], description: "Ordenar también por esa columna" },
  { keys: ["Ctrl", "Z"], description: "Deshacer el último cambio de la lista" },
];

function Keys({ keys }: { keys: string[] }) {
  return (
    <span className="flex shrink-0 items-center gap-1">
      {keys.map((key, index) => (
        <React.Fragment key={key}>
          {index > 0 && <span className="text-tf-micro text-muted-foreground">+</span>}
          <Kbd className="text-foreground px-1.5">{key}</Kbd>
        </React.Fragment>
      ))}
    </span>
  );
}

function Group({ title, rows }: { title: string; rows: ShortcutRow[] }) {
  return (
    <section className="space-y-2">
      <h3 className="text-tf-meta text-muted-foreground font-semibold">{title}</h3>
      <ul className="space-y-1">
        {rows.map((row) => (
          <li key={row.description} className="text-tf-body flex items-center justify-between gap-4">
            <span className="text-muted-foreground min-w-0 truncate">{row.description}</span>
            <Keys keys={row.keys} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * Overlay de ayuda de atajos, abierto con `?`.
 *
 * Los atajos existían pero eran indescubribles: sólo ⌘K estaba anunciado, en el
 * botón de búsqueda del TopNav. La lista de navegación se deriva de
 * `NUMBER_SHORTCUTS` para que no pueda desincronizarse del hook que la
 * implementa.
 */
export function KeyboardHelp() {
  const open = useUiStore((s) => s.shortcutsHelpOpen);
  const setOpen = useUiStore((s) => s.setShortcutsHelpOpen);
  const search = useSearchParams();
  const enLicitaciones = usePathname() === "/detalle";
  const enPlazo = enLicitaciones && !pideHistorico((param) => search.get(param));

  const navigation: ShortcutRow[] = NUMBER_SHORTCUTS.map((shortcut) => ({
    keys: [shortcut.key],
    description: `Ir a ${shortcut.label}`,
  }));

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="w-full max-w-md p-6">
        <DialogTitle>Atajos de teclado</DialogTitle>
        <DialogDescription className="mt-1">
          Los atajos de una sola tecla no actúan mientras escribes en un campo o navegas dentro de un menú.
        </DialogDescription>
        <div className="mt-5 space-y-5">
          {enLicitaciones && (
            <Group
              title="En Licitaciones"
              rows={enPlazo ? [...LICITACIONES_SHORTCUTS, ...SOLO_EN_PLAZO] : LICITACIONES_SHORTCUTS}
            />
          )}
          {enPlazo && (
            <section className="space-y-2">
              <h3 className="text-tf-meta text-muted-foreground font-semibold">Frases para filtrar</h3>
              <ul className="text-tf-body text-muted-foreground space-y-1">
                {EJEMPLOS.map((ejemplo) => (
                  <li key={ejemplo}>«{ejemplo}»</li>
                ))}
              </ul>
            </section>
          )}
          <Group title="General" rows={GENERAL_SHORTCUTS} />
          <Group title="Navegación" rows={navigation} />
        </div>
      </DialogContent>
    </Dialog>
  );
}
