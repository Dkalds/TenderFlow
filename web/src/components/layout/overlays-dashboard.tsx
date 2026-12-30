"use client";

/**
 * Overlays del dashboard, bajo demanda.
 *
 * La paleta (⌘K), el asistente, la bandeja de comparación, la ayuda de atajos y
 * la ficha flotante están cerrados al entrar en cualquier pantalla, y aun así
 * viajaban en el First Load de todas: el asistente con react-markdown y remark-gfm, la paleta
 * con cmdk. Aquí queda montado solo lo mínimo —la suscripción a su store— y
 * cada cuerpo se descarga la primera vez que hace falta.
 *
 * Los atajos no viven aquí sino en `useKeyboardShortcuts` (`DashboardShell`),
 * que solo cambia el store: ⌘K y «?» funcionan antes de que exista la paleta o
 * la ayuda, y la abren a la primera. Las APIs de apertura (`useUiStore`,
 * `useAsistente`, `useBandejaComparacion`) no cambian.
 *
 * `ssr: false` en todos: ninguno pinta nada en el HTML del servidor, porque
 * todos arrancan cerrados.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { useQueryState } from "nuqs";
import { useFichaFlotante } from "@/components/ficha/enlace-ficha";
import { useBandejaComparacion } from "@/hooks/use-comparacion";
import { alQuedarOcioso } from "@/lib/al-quedar-ocioso";
import { useAsistente } from "@/lib/asistente-store";
import { useUiStore } from "@/lib/ui-store";

/**
 * La primera apertura de la paleta, mientras llega su código: el mismo marco,
 * vacío. Sin animación, igual que la paleta (se abre con el teclado, cientos
 * de veces al día), y con el fondo que la cierra como en la de verdad.
 */
function PaletaCargando() {
  const cerrar = useUiStore((s) => s.setCommandOpen);
  return (
    <div
      className="fixed inset-0 z-[60] flex items-start justify-center p-4 pt-[12vh] sm:pt-[18vh]"
      role="dialog"
      aria-modal="true"
      aria-label="Paleta de comandos"
      aria-busy="true"
    >
      <button
        type="button"
        aria-label="Cerrar paleta de comandos"
        className="bg-scrim absolute inset-0"
        onClick={() => cerrar(false)}
      />
      {/* Calca la paleta: superficie opaca de capa modal y `shadow-lg`. */}
      <div className="border-border bg-popover text-tf-body text-muted-foreground relative z-10 flex h-12 w-full max-w-xl items-center rounded-xl border px-3 shadow-lg">
        Cargando…
      </div>
    </div>
  );
}

const CommandPalette = dynamic(() => import("@/components/command-palette").then((modulo) => modulo.CommandPalette), {
  ssr: false,
  loading: PaletaCargando,
});
const AsistentePanel = dynamic(
  () => import("@/components/asistente/asistente-panel").then((modulo) => modulo.AsistentePanel),
  { ssr: false },
);
const BandejaComparacion = dynamic(
  () => import("@/components/pliego/comparacion-bandeja").then((modulo) => modulo.BandejaComparacion),
  { ssr: false },
);
// Arrastra los bloques de la ficha (IA, documentos, eventos): llega con el primer clic.
const FichaFlotante = dynamic(
  () => import("@/components/ficha/ficha-flotante").then((modulo) => modulo.FichaFlotante),
  {
    ssr: false,
  },
);
const KeyboardHelp = dynamic(() => import("@/components/keyboard-help").then((modulo) => modulo.KeyboardHelp), {
  ssr: false,
});
const CorreoTelemetry = dynamic(
  () => import("@/components/correo-telemetry").then((modulo) => modulo.CorreoTelemetry),
  { ssr: false },
);

/**
 * `true` desde la primera vez que `abierto` lo es, y ya para siempre.
 *
 * El asistente y la ayuda son un Sheet y un Dialog: tienen que seguir montados
 * al cerrarse para que se vea su animación de salida. Y el asistente guarda la
 * conversación en su estado —es el único, para toda la consola—, así que
 * desmontarlo al cerrar la borraría.
 */
function useAbiertoAlgunaVez(abierto: boolean): boolean {
  const [visto, setVisto] = React.useState(abierto);
  if (abierto && !visto) setVisto(true);
  return visto || abierto;
}

function PaletaDiferida() {
  const abierta = useUiStore((s) => s.commandOpen);
  // La paleta es la entrada de ⌘K y del buscador de la barra de ámbito: se
  // adelanta en cuanto el navegador queda ocioso, para que la primera apertura
  // no espere a la red. Llega después de pintar, así que no cuenta en el First
  // Load. Si falla, se reintenta al abrirla.
  React.useEffect(() => alQuedarOcioso(() => void import("@/components/command-palette").catch(() => undefined)), []);
  // Solo mientras está abierta: la paleta se monta limpia en cada apertura
  // (sin búsqueda previa ni efecto de reseteo) y no tiene salida animada.
  return abierta ? <CommandPalette /> : null;
}

function AsistenteDiferido() {
  const abierto = useAsistente((s) => s.abierto);
  const visto = useAbiertoAlgunaVez(abierto);
  return visto ? <AsistentePanel /> : null;
}

/** F2.8 — la bandeja sigue a mano al cambiar de pantalla mientras tenga algo. */
function BandejaDiferida() {
  const conExpedientes = useBandejaComparacion((s) => s.items.length > 0);
  return conExpedientes ? <BandejaComparacion /> : null;
}

function AyudaAtajosDiferida() {
  const abierta = useUiStore((s) => s.shortcutsHelpOpen);
  const vista = useAbiertoAlgunaVez(abierta);
  return vista ? <KeyboardHelp /> : null;
}

/**
 * La ficha de una licitación junto a la pantalla actual (`?ver=`, ver
 * `enlace-ficha.tsx`). No va en `OverlaysDashboard`: a partir de `xl` se ancla
 * como columna del marco y desplaza la pantalla, así que la monta el layout en
 * la ranura `lateral` de `ConsoleFrame`.
 */
export function FichaFlotanteDiferida() {
  const [idExterno] = useFichaFlotante();
  const vista = useAbiertoAlgunaVez(Boolean(idExterno));
  return vista ? <FichaFlotante /> : null;
}

/** No pinta nada: cuenta la llegada desde un enlace de correo (`?correo=`) y quita la marca. */
function CorreoDiferido() {
  const [marca] = useQueryState("correo");
  return marca ? <CorreoTelemetry /> : null;
}

export function OverlaysDashboard() {
  return (
    <>
      <CorreoDiferido />
      <PaletaDiferida />
      <AsistenteDiferido />
      <BandejaDiferida />
      <AyudaAtajosDiferida />
    </>
  );
}
