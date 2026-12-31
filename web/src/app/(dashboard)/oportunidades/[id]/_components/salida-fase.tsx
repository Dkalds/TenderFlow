"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { Check } from "lucide-react";
import { toast } from "@/lib/toast";
import { EnlaceIr, SUPERFICIE_PANEL, TONO_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { useUpdatePursuit, type Pursuit, type PursuitStatus, type UpdatePursuitInput } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
/** Mismo motivo que en el tablero: solo pesan cuando se van a abrir de verdad. */
const DialogoCierre = dynamic(() => import("../../_components/dialogo-cierre").then((modulo) => modulo.DialogoCierre), {
  ssr: false,
});
const DialogoPresentada = dynamic(
  () => import("../../_components/dialogo-presentada").then((modulo) => modulo.DialogoPresentada),
  { ssr: false },
);
import { useSalidaFase } from "../../_hooks/use-salida-fase";
import { resultadosPermitidos } from "../../_lib/flujo";
import type { LugarPaso } from "../../_lib/salida-fase";

/** El verbo de cada lugar: qué pasa al pulsar junto a un paso pendiente. */
const VERBO_DE_LUGAR: Record<LugarPaso, string> = {
  responsable: "Asignar",
  proxima: "Añadir",
  oferta: "Anotar",
  contraste: "Ver requisitos",
  kit: "Ver el kit",
  decision: "Ir a la decisión",
  campos: "Completar",
  entrega: "Ver el control",
};

const ENLACE_DE_LUGAR =
  "tf-pressable diana-tactil text-primary hover:bg-primary-selected text-tf-meta -my-0.5 inline-flex min-h-6 flex-none items-center rounded-md px-2 font-semibold";

/**
 * Lo que falta para salir de la fase actual, y el único botón que la mueve.
 *
 * Los pasos salen de datos reales (`_lib/salida-fase.ts`), con lo que ya piden
 * los paneles de esta misma pestaña (`_hooks/use-salida-fase.ts`). Los bloqueos
 * del control de entrega que no son un paso se cuentan en una línea: su sitio es
 * el propio control, bastante más abajo.
 *
 * Cada paso pendiente que se completa desde la ficha lleva su botón, y
 * `onCompletar` dice a la ficha adónde llevar: la lista decía qué faltaba y
 * había que ir a buscar dónde se arreglaba.
 *
 * Avanzar es un PATCH de `status` con `expected_version`, igual que arrastrar
 * en el tablero: si alguien del equipo la movió mientras la ficha estaba
 * abierta, el 409 lo dice en vez de pisar su cambio. «Marcar presentada» no
 * tiene vuelta atrás y pregunta siempre (`DialogoPresentada`).
 */
export function SalidaDeFase({ pursuit, onCompletar }: { pursuit: Pursuit; onCompletar?: (lugar: LugarPaso) => void }) {
  const { salida, bloqueos, comprobando, incompleta } = useSalidaFase(pursuit);
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo mover la oportunidad" });
  const [cerrando, setCerrando] = React.useState(false);
  const [presentando, setPresentando] = React.useState(false);
  const tituloId = React.useId();

  const aplicar = (cambios: UpdatePursuitInput & { status: PursuitStatus }) => {
    actualizar.mutate(cambios, {
      onSuccess: () => toast.success(`Pasa a ${statusLabel(cambios.status)}`),
    });
  };

  const accion = salida.accion;
  const bloqueo = accion?.tipo === "avanzar" ? accion.bloqueo : null;
  // Retirar cabe desde cualquier fase abierta, pero no se duplica: cuando la
  // acción principal ya abre el diálogo, ese diálogo lo ofrece.
  const retirarAparte = accion?.tipo === "avanzar" && resultadosPermitidos(pursuit).length > 0;
  const preparando = pursuit.status === "preparing";
  const pendientes = salida.pasos.some((paso) => paso.hecho !== true);
  // Sólido solo si consta que está todo: mientras se comprueba, o si no se pudo, no.
  const conDudas = preparando && (pendientes || bloqueos.length > 0 || comprobando || incompleta);

  const avanzar = () => {
    if (!accion) return;
    if (accion.tipo === "cerrar") setCerrando(true);
    else if (accion.destino === "submitted") setPresentando(true);
    else aplicar({ status: accion.destino, expected_version: pursuit.version });
  };

  return (
    // El énfasis es el borde primario sobre la superficie de siempre, no un
    // relleno de color (regla de superficies de `console/panel`).
    <section
      aria-labelledby={tituloId}
      className={cn(SUPERFICIE_PANEL, TONO_PANEL.accent, "px-4 py-4 md:px-5 md:py-5")}
    >
      <div className="mb-4 flex items-baseline justify-between gap-3">
        <h2 id={tituloId} className="font-display text-tf-title font-semibold text-balance">
          {salida.titulo}
        </h2>
        <span className="tf-tnum text-muted-foreground text-tf-body flex-none font-medium">
          {salida.hechos} de {salida.pasos.length}
        </span>
      </div>

      {/* Dos columnas desde `md`: en una, el verbo de cada paso quedaba a media
          pantalla de su texto. */}
      <ul className="mb-5 grid gap-x-10 gap-y-3 md:grid-cols-2">
        {salida.pasos.map((paso) => (
          <li key={paso.clave} className="flex items-start gap-2">
            <span
              aria-hidden="true"
              className={cn(
                "mt-0.5 grid h-4 w-4 flex-none place-items-center rounded-full",
                paso.hecho === true
                  ? "bg-success text-success-foreground"
                  : paso.hecho === false
                    ? "border-divider border-[1.5px]"
                    : "border-divider border-[1.5px] border-dashed",
              )}
            >
              {paso.hecho === true ? <Check className="h-2.5 w-2.5" /> : null}
            </span>
            <span className="min-w-0 flex-1">
              <span className={cn("text-tf-body", paso.hecho === true && "text-muted-foreground")}>{paso.texto}</span>
              {paso.requerido && paso.hecho !== true ? (
                <span className="text-muted-foreground text-tf-micro"> · obligatorio</span>
              ) : null}
              {paso.detalle ? <span className="text-muted-foreground text-tf-micro block">{paso.detalle}</span> : null}
            </span>
            {paso.hecho === false && paso.lugar && onCompletar ? (
              <button
                type="button"
                // El nombre accesible empieza por el texto visible (WCAG
                // 2.5.3) y dice de qué paso es: diez «Añadir» sueltos no
                // distinguen nada para quien navega por controles.
                aria-label={`${VERBO_DE_LUGAR[paso.lugar]}: ${paso.texto}`}
                onClick={() => paso.lugar && onCompletar(paso.lugar)}
                className={ENLACE_DE_LUGAR}
              >
                {VERBO_DE_LUGAR[paso.lugar]}
              </button>
            ) : null}
          </li>
        ))}
      </ul>

      {/* Hasta que llega el kit no se sabe qué bloqueos son suyos. */}
      {bloqueos.length > 0 && !comprobando ? (
        <div className="mb-5 flex flex-wrap items-center gap-x-4 gap-y-1">
          <p className="text-destructive text-tf-body font-medium">
            {bloqueos.length === 1 ? "Un bloqueo" : `${bloqueos.length} bloqueos`}
            {pendientes ? " más" : ""} en Control de entrega
          </p>
          {onCompletar ? (
            <button type="button" onClick={() => onCompletar("entrega")} className={cn(ENLACE_DE_LUGAR, "-ml-2")}>
              {VERBO_DE_LUGAR.entrega}
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        {accion ? (
          <Button
            variant={conDudas ? "outline" : "default"}
            disabled={bloqueo != null || actualizar.isPending}
            onClick={avanzar}
          >
            {accion.etiqueta}
          </Button>
        ) : null}
        {retirarAparte ? (
          <Button variant="ghost" onClick={() => setCerrando(true)}>
            Retirar…
          </Button>
        ) : null}
        <p className="text-muted-foreground text-tf-meta min-w-[14rem] flex-1">{bloqueo ?? salida.nota}</p>
        {/* Ganada, lo que toca ya no está en esta ficha: es ejecutar el contrato. */}
        {pursuit.status === "won" ? (
          <EnlaceIr href={`/oportunidades?vista=cartera&obligaciones=${pursuit.id}`}>
            Ver el contrato en Contratos
          </EnlaceIr>
        ) : null}
      </div>

      {cerrando ? (
        <DialogoCierre
          pursuit={pursuit}
          resultados={resultadosPermitidos(pursuit)}
          onCancelar={() => setCerrando(false)}
          onConfirmar={(cambios) => {
            setCerrando(false);
            aplicar(cambios);
          }}
        />
      ) : null}
      {/* También con la fase ya cambiada: el diálogo dice si la movió otra persona. */}
      {presentando ? <DialogoPresentada pursuit={pursuit} onCerrar={() => setPresentando(false)} /> : null}
    </section>
  );
}
