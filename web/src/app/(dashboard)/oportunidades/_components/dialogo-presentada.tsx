"use client";

import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { PanelError } from "@/components/console/panel";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { invalidatePursuits, usePursuit, useUpdatePursuit, type Pursuit } from "@/hooks/use-pursuits";
import { importeDeTexto } from "@/lib/forms/valores";
import { descripcionDeConflicto, detalleTecnico, getErrorMessage, META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { pursuitKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { cn, diaISO } from "@/lib/utils";
import { useSalidaFase } from "../_hooks/use-salida-fase";
import type { PasoSalida } from "../_lib/salida-fase";

const enTexto = (paso: PasoSalida) => (paso.detalle ? `${paso.texto} · ${paso.detalle}` : paso.texto);

/**
 * A quién se le devuelve el foco al cerrar: Radix solo lo hace con un
 * `DialogTrigger`, y aquí no lo hay. Desde «Mover a» el foco sigue en una opción
 * que desaparece con su menú, así que vale el botón que lo abrió.
 */
function disparador(): HTMLElement | null {
  const activo = document.activeElement;
  const menu = activo?.closest('[role="menu"]');
  if (menu) return document.getElementById(menu.getAttribute("aria-labelledby") ?? "");
  return activo instanceof HTMLElement ? activo : null;
}

/**
 * Presentar tampoco es mover: no tiene vuelta atrás y desde ahí la oportunidad
 * deja de contar como plazo pendiente. Por eso se pregunta siempre, venga de la
 * ficha, del arrastre o de «Mover a», y se dice qué falta sin impedirlo: avanzar
 * con pasos pendientes lo decide el equipo.
 *
 * La petición vive aquí, y no en quien lo abre, para que el diálogo siga abierto
 * con lo escrito si falla. Hasta que la API responde no se mueve nada; desde ahí
 * y hasta `onReleida`, la lista de quien lo abre puede traer aún la fase vieja.
 */
export function DialogoPresentada({
  pursuit: alAbrir,
  onCerrar,
  onAceptada,
  onReleida,
}: {
  pursuit: Pursuit;
  onCerrar: () => void;
  onAceptada?: (id: number) => void;
  onReleida?: (id: number) => void;
}) {
  const cliente = useQueryClient();
  const id = String(alAbrir.id);
  // La del detalle y no la de quien lo abre: en un tablero filtrado, la tarjeta
  // puede salir de la lista y cada reintento iría con la versión vieja.
  const detalle = usePursuit(id);
  const pursuit = detalle.data && detalle.data.version >= alAbrir.version ? detalle.data : alAbrir;
  // Solo se pide el precio que falta: con uno puesto, sería alargar una confirmación.
  const faltaPrecio = pursuit.offer_price_eur == null;
  const [precio, setPrecio] = React.useState("");
  const importe = faltaPrecio ? importeDeTexto(precio) : null;
  const errorPrecio =
    faltaPrecio && precio.trim() !== "" && importe === null
      ? "Escribe un importe en euros: solo cifras, sin signo negativo."
      : null;
  // Con el precio escrito, su paso deja de faltar sin esperar a guardarlo.
  const { salida, bloqueos, ...lectura } = useSalidaFase(
    importe === null ? pursuit : { ...pursuit, offer_price_eur: importe },
  );
  const comprobando = lectura.refrescando || detalle.isFetching;
  const incompleta = lectura.incompleta || detalle.error != null || detalle.isPaused;
  // Lo que haya en caché puede tener minutos, y esto no tiene vuelta atrás: todo
  // se vuelve a pedir al abrir y tras un conflicto. El control cuelga del
  // detalle; el kit y el contraste, no.
  const releer = React.useCallback(() => {
    for (const queryKey of [pursuitKeys.detail(id), pursuitKeys.kits(id), pursuitKeys.checklist(id)]) {
      void cliente.invalidateQueries({ queryKey }, { cancelRefetch: false });
    }
  }, [cliente, id]);
  React.useEffect(releer, [releer]);
  const actualizar = useUpdatePursuit(id, META_ERROR_EN_LINEA, () => {
    toast.success(`«${titulo}» pasa a Presentada`);
    onAceptada?.(alAbrir.id);
    onCerrar();
  });
  // En otra fase, los pasos que da `salida` son los de esa y no se pintan.
  const preparando = pursuit.status === "preparing";
  // Ya no se puede presentar: mandarlo otra vez pisaría la fecha de quien lo hizo.
  const movida = !preparando && !actualizar.isPending && !actualizar.isSuccess;
  const hoy = diaISO();
  const [fecha, setFecha] = React.useState(hoy);
  const [abiertoDesde] = React.useState(disparador);
  const fechaId = React.useId();
  const precioId = React.useId();
  const descripcionId = React.useId();

  const titulo = pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`;
  const errorFecha = !fecha ? "Pon la fecha en que se presentó." : fecha > hoy ? "La fecha no puede ser futura." : null;
  const listas = [
    { rotulo: "Sin completar", textos: salida.pasos.filter((paso) => paso.hecho === false).map(enTexto) },
    { rotulo: "Bloqueos del control de entrega", textos: bloqueos, bloquea: true },
    { rotulo: "Sin datos para comprobarlo", textos: salida.pasos.filter((paso) => paso.hecho === null).map(enTexto) },
  ].filter((lista) => lista.textos.length > 0);
  const mensajeError = descripcionDeConflicto(actualizar.error)
    ? "Alguien del equipo la cambió mientras la tenías abierta. Ya ves lo último: repásalo y vuelve a marcarla."
    : getErrorMessage(actualizar.error, "accion");

  const confirmar = async () => {
    try {
      await actualizar.mutateAsync({
        status: "submitted",
        fecha_presentacion: fecha,
        ...(importe === null ? {} : { offer_price_eur: importe }),
        expected_version: pursuit.version,
      });
      onReleida?.(alAbrir.id);
    } catch (error) {
      // Se pinta abajo, con el diálogo abierto. Tras un conflicto hace falta la
      // versión nueva: sin ella, cada reintento volvería a chocar.
      if (descripcionDeConflicto(error)) {
        void invalidatePursuits(cliente, id);
        releer();
      }
    }
  };

  return (
    // Con la petición en camino ya no hay nada que cancelar.
    <Dialog open onOpenChange={(abierto) => (abierto || actualizar.isPending ? undefined : onCerrar())}>
      <DialogContent
        // El foco entra en la fecha: sin esto, un lector de pantalla se saltaría
        // la lista de lo que falta.
        aria-describedby={descripcionId}
        onCloseAutoFocus={(evento) => {
          evento.preventDefault();
          abiertoDesde?.focus();
        }}
        className="max-h-[calc(100dvh-2rem)] w-[min(27.5rem,calc(100vw-2rem))] overflow-y-auto p-5"
      >
        <DialogTitle>¿Marcar como presentada?</DialogTitle>
        <div id={descripcionId} className="mt-1 mb-4 space-y-3">
          <DialogDescription>{titulo}</DialogDescription>
          <div role="status" className="text-tf-body space-y-3">
            {comprobando ? (
              <p className="text-muted-foreground">Comprobando qué falta…</p>
            ) : movida ? (
              <p>Alguien del equipo ya la ha movido: está en «{statusLabel(pursuit.status)}».</p>
            ) : !preparando ? null : (
              <>
                {listas.map(({ rotulo, textos, bloquea }) => (
                  <div key={rotulo}>
                    <p className="font-medium">{rotulo}</p>
                    <ul className={cn("mt-1 list-disc space-y-1 pl-5", bloquea && "text-destructive")}>
                      {textos.map((texto) => (
                        <li key={texto}>{texto}</li>
                      ))}
                    </ul>
                  </div>
                ))}
                {incompleta ? (
                  <p className="text-destructive">No se pudo comprobar todo: puede faltar algo más.</p>
                ) : listas.length === 0 ? (
                  <p className="text-muted-foreground">No queda ningún paso pendiente ni bloqueo de entrega.</p>
                ) : null}
              </>
            )}
          </div>
        </div>

        {movida ? null : (
          <>
            <Field label="Presentada el" htmlFor={fechaId} error={errorFecha} className="mb-4">
              <Input
                id={fechaId}
                type="date"
                max={hoy}
                value={fecha}
                disabled={actualizar.isPending}
                onChange={(event) => setFecha(event.target.value)}
              />
            </Field>

            {faltaPrecio ? (
              <Field
                label="Precio ofertado, sin IVA (€)"
                htmlFor={precioId}
                hint="Opcional: también puedes anotarlo después."
                error={errorPrecio}
                className="mb-4"
              >
                <Input
                  id={precioId}
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="p. ej. 170000"
                  value={precio}
                  disabled={actualizar.isPending}
                  onChange={(event) => setPrecio(event.target.value)}
                />
              </Field>
            ) : null}

            <p className="text-muted-foreground text-tf-meta mb-4">
              No se puede deshacer: después solo cabe registrar el resultado o retirarla.
            </p>
          </>
        )}

        {actualizar.error && !movida ? (
          <PanelError
            variant="inline"
            title="No se pudo marcar como presentada"
            message={mensajeError}
            detail={detalleTecnico(actualizar.error, mensajeError)}
            className="pt-0"
          />
        ) : null}

        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={actualizar.isPending} onClick={onCerrar}>
            {movida ? "Cerrar" : "Cancelar"}
          </Button>
          {movida ? null : (
            <Button
              size="sm"
              disabled={comprobando || errorFecha !== null || errorPrecio !== null}
              // `aria-disabled` mientras se envía: con `disabled` el foco caería al
              // `body` y, si falla, quien va con teclado tendría que volver a entrar.
              aria-disabled={actualizar.isPending || undefined}
              className="aria-disabled:opacity-50"
              onClick={() => (actualizar.isPending ? undefined : void confirmar())}
            >
              {actualizar.isPending ? "Marcando…" : "Marcar presentada"}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
