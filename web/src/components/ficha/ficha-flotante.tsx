"use client";

/**
 * La ficha de una licitación junto a cualquier pantalla de la consola (ver
 * `enlace-ficha.tsx`).
 *
 * **Desde `xl` va anclada**: es una columna del marco (`ConsoleFrame`, ranura
 * `lateral`) y la pantalla se estrecha para dejarle sitio, igual que el
 * inspector de `/detalle` y el del Radar. Por debajo de `xl` no caben las dos
 * cosas y entra como panel lateral encima.
 *
 * **No es modal** en ningún caso: sin velo y sin cerrar al pulsar fuera, para
 * que la lista siga viva y otro clic cambie la ficha en vez de cerrarla. Se
 * cierra con Esc, con la X o navegando atrás. Es el mismo `DetailInspector` que
 * el de `/detalle`, así que no hay dos fichas que puedan divergir; «Ficha
 * completa» lleva a `/detalle`, que sabe volver a esta pantalla.
 *
 * `GET /licitaciones/{id}` no trae el score: se pide aparte por el id y la ficha
 * no lo espera.
 */
import * as React from "react";
import { usePathname, useRouter } from "next/navigation";
import { useModoInspector } from "@/app/(dashboard)/radar/_hooks/use-media-query";
import { DetailInspector } from "@/components/detail-inspector";
import { PanelError } from "@/components/console/panel";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useHidratado } from "@/hooks/use-hidratado";
import { useLicitacion, usePuntuacion } from "@/hooks/use-licitacion";
import { useFilters } from "@/lib/filters";
import { conPuntuacion, type LicitacionDetail } from "@/lib/licitacion-detail";
import { useFichaFlotante } from "./enlace-ficha";
import { rutaFichaCompleta } from "./origen-ficha";

export function FichaFlotante() {
  const [abierta, setVer] = useFichaFlotante();
  // La última abierta sigue pintada mientras el panel sale al cerrarse.
  const [idExterno, setIdExterno] = React.useState(abierta);
  if (abierta && abierta !== idExterno) setIdExterno(abierta);
  const router = useRouter();
  const pathname = usePathname();
  const modo = useModoInspector();
  // En la hidratación `modo` es el del servidor («tarjeta»): sin esto, con
  // `?ver=` en la URL el escritorio montaba un instante el Sheet modal.
  const hidratado = useHidratado();
  const anclada = modo === "anclado";
  // El mismo GET y la misma clave que /detalle, que lo tipa con `lib/licitacion-detail`
  // (campos opcionales como `null`): de ahí el `as` del inspector.
  const { data, error, refetch } = useLicitacion(idExterno);
  // Las listas de estas dos pantallas puntúan con la tecnología del ámbito: sin
  // ella, la misma licitación salía con otra puntuación en la ficha de al lado.
  const { tecnologias } = useFilters();
  const puntuaConTecnologia = pathname === "/radar" || pathname === "/resumen";
  const { data: puntuacion } = usePuntuacion(idExterno, puntuaConTecnologia ? tecnologias[0] : undefined);
  // Anclada junto al Radar, el aviso de perfil ya lo da su lista: dos veces sobra.
  const signals = anclada && pathname === "/radar" ? null : puntuacion?.signals;
  const cerrar = () => void setVer(null, { history: "replace" });

  // El `Sheet` trae su Esc; la columna anclada no, y lo mismo vale para el
  // teclado de /detalle: se ignora dentro de un campo de texto, y lo que ya
  // atendió otra capa (la paleta, un menú) llega con `defaultPrevented`.
  React.useEffect(() => {
    if (!anclada || !abierta) return;
    const alPulsar = (evento: KeyboardEvent) => {
      const destino = evento.target as HTMLElement | null;
      const escribiendo = destino?.tagName === "INPUT" || destino?.tagName === "TEXTAREA" || destino?.isContentEditable;
      if (evento.key !== "Escape" || evento.defaultPrevented || escribiendo) return;
      void setVer(null, { history: "replace" });
    };
    window.addEventListener("keydown", alPulsar);
    return () => window.removeEventListener("keydown", alPulsar);
  }, [anclada, abierta, setVer]);

  // Abierta con el teclado, el foco pasa a la columna y vuelve al cerrarla: va
  // después de la pantalla en el DOM, y llegar tabulando exigía recorrerla entera.
  // Con el ratón no se mueve. El `Sheet` ya lo hace por su cuenta.
  const columna = React.useRef<HTMLDivElement>(null);
  const enColumna = anclada && Boolean(abierta);
  React.useEffect(() => {
    const origen = document.activeElement;
    if (!enColumna || !(origen instanceof HTMLElement) || !origen.matches(":focus-visible")) return;
    columna.current?.focus({ preventScroll: true });
    return () => {
      if (document.activeElement === document.body) origen.focus({ preventScroll: true });
    };
  }, [enColumna]);

  const cuerpo =
    data && data.id_externo === idExterno ? (
      // Una ficha por expediente: el scroll y la pestaña no pasan a la siguiente.
      <DetailInspector
        key={data.id_externo}
        licitacion={conPuntuacion(data as LicitacionDetail, puntuacion?.puntuada, signals)}
        onClose={cerrar}
        onExpandir={() => router.push(rutaFichaCompleta(data.id_externo, pathname + window.location.search))}
      />
    ) : error ? (
      <PanelError title="No se pudo abrir la ficha" error={error} onRetry={() => void refetch()} className="m-4" />
    ) : (
      <div className="flex flex-col gap-3 p-4" aria-busy="true">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-7 w-full" />
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="mt-2 h-24 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );

  if (anclada) {
    // Sin animación de salida, como el inspector de /detalle: desaparece con `?ver=`.
    return abierta ? (
      <div
        ref={columna}
        data-slot="ficha-flotante"
        tabIndex={-1}
        className="border-divider bg-card flex w-[clamp(30rem,40vw,46rem)] flex-none flex-col border-l focus-visible:-outline-offset-2!"
      >
        {cuerpo}
      </div>
    ) : null;
  }

  return (
    // Modal por debajo de `md`: a 94vw tapa la lista, y sin trampa de foco el
    // Tab seguía por filas ocultas detrás del panel (WCAG 2.4.3 y 2.4.11). En
    // tableta no: la lista de al lado se sigue usando con la ficha abierta.
    <Sheet
      open={Boolean(abierta)}
      modal={modo === "tarjeta" && hidratado}
      onOpenChange={(abierto) => !abierto && cerrar()}
    >
      <SheetContent
        side="right"
        data-slot="ficha-flotante"
        // Mismo marco que el `Sheet` de /detalle: el inspector trae su ritmo
        // (`p-0`) y su propio «Cerrar · Esc» (`[&>button]:hidden`).
        className="flex w-[min(36rem,94vw)] flex-col gap-0 p-0 sm:max-w-none [&>button]:hidden"
        aria-describedby={undefined}
        onInteractOutside={(evento) => evento.preventDefault()}
      >
        <SheetTitle className="sr-only">Ficha de la licitación</SheetTitle>
        {cuerpo}
      </SheetContent>
    </Sheet>
  );
}
