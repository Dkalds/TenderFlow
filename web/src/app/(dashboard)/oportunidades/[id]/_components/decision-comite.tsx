"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { toast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { decisionLabel } from "@/components/pursuits/pursuit-presenters";
import { useUpdatePursuit, type Pursuit, type PursuitDecision } from "@/hooks/use-pursuits";
import { EMPTY, cn, formatDate } from "@/lib/utils";

// Solo se pinta antes de la fase «Decisión»: su popover no viaja con la ficha.
const DecidirYa = dynamic(() => import("./decidir-ya").then((modulo) => modulo.DecidirYa), {
  loading: () => (
    <Button type="button" variant="tinted" size="sm" disabled>
      Decidir ya
    </Button>
  ),
});

const OPCIONES: readonly PursuitDecision[] = ["go", "no_go"];

/**
 * El GO/NO-GO, con su motivo, donde se toma: en la fase «Decisión».
 *
 * Después de esa fase se lee pero no se edita, y no por gusto de bloquear: la
 * API exige GO para preparar o presentar, y un NO-GO sólo lo admite mientras la
 * oportunidad está en «Decisión» o retirada (`services/pursuits_reglas.py`). Ofrecer
 * los botones ahí sería ofrecer un 422. Para los casos raros —corregir una
 * decisión de una oportunidad ya avanzada— sigue estando el formulario completo
 * de «Todos los campos».
 *
 * **Antes de esa fase también se puede decidir**, con «Decidir ya»: la API deja
 * que un GO lleve la oportunidad directa a «Preparando oferta» desde cualquier
 * fase anterior, y un NO-GO la retira. Es la misma capa que ofrece la fila de
 * la Agenda (`DecidirGoNoGo`): quien ya lo tiene claro no tiene por qué pulsar
 * antes «cualificar» y «llevar a decisión».
 *
 * El motivo no es opcional: la API rechaza una decisión sin él, y es lo
 * único que explica en el historial por qué se fue o no se fue a esta
 * licitación.
 *
 * Antes de llegar a «Decisión», y sin decisión tomada, es una sola línea: un
 * bloque entero que solo decía «todavía no» ocupaba el segundo puesto de la
 * ficha en las dos fases en que no se puede hacer nada con él.
 */
export function DecisionComite({ pursuit }: { pursuit: Pursuit }) {
  const editable = pursuit.status === "go_no_go";
  const todaviaNo =
    pursuit.decision === "pending" && (pursuit.status === "identified" || pursuit.status === "qualifying");
  // El aviso va en el hook: guardar cambia la versión, la ficha vuelve a montar
  // este bloque y el `onSuccess` de `mutate` ya no llegaría a correr.
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la decisión" }, () =>
    toast.success("Decisión guardada"),
  );
  const [decision, setDecision] = React.useState<PursuitDecision>(pursuit.decision);
  const [motivo, setMotivo] = React.useState(pursuit.decision_reason ?? "");
  const motivoId = React.useId();

  const sucio = decision !== pursuit.decision || motivo.trim() !== (pursuit.decision_reason ?? "").trim();
  const faltaMotivo = decision !== "pending" && motivo.trim() === "";

  const estado =
    pursuit.decision === "pending"
      ? "Sin decidir"
      : `${decisionLabel(pursuit.decision)}${pursuit.decision_at ? ` · ${formatDate(pursuit.decision_at)}` : ""}`;

  const guardar = () => {
    actualizar.mutate({
      decision,
      decision_reason: motivo.trim() || null,
      expected_version: pursuit.version,
    });
  };

  if (todaviaNo) {
    return (
      <section
        id="ficha-decision"
        tabIndex={-1}
        aria-label="Decisión del comité"
        className={cn(SUPERFICIE_PANEL, "flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 outline-none md:px-5")}
      >
        <PanelTitle title="Decisión del comité" className="mb-0" />
        {/* `basis-48`: si no le quedan 12 rem junto al rótulo, baja a su línea
            en vez de partirse en una columna de dos palabras (móvil). */}
        <p className="text-muted-foreground text-tf-meta flex-1 basis-48">
          Se toma en la fase «Decisión», o antes si ya está claro.
        </p>
        <DecidirYa
          version={pursuit.version}
          guardando={actualizar.isPending}
          onGuardar={(cambio, alGuardar) => actualizar.mutate(cambio, { onSuccess: alGuardar })}
        />
      </section>
    );
  }

  return (
    <section
      id="ficha-decision"
      tabIndex={-1}
      aria-label="Decisión del comité"
      className={cn(SUPERFICIE_PANEL, "px-4 py-4 outline-none md:px-5")}
    >
      <PanelTitle title="Decisión del comité" hint={estado} />

      {editable ? (
        <>
          <div className="mb-3 flex gap-1.5">
            {OPCIONES.map((opcion) => (
              <button
                key={opcion}
                type="button"
                aria-pressed={decision === opcion}
                onClick={() => setDecision(decision === opcion ? "pending" : opcion)}
                className={cn(
                  "tf-pressable text-tf-body h-8 rounded-md border px-5 font-semibold",
                  decision === opcion
                    ? opcion === "go"
                      ? "border-success/50 bg-success/10 text-success"
                      : "border-destructive/50 bg-destructive/10 text-destructive"
                    : "border-input text-muted-foreground hover:text-foreground",
                )}
              >
                {decisionLabel(opcion)}
              </button>
            ))}
          </div>

          <Field label="Motivo de la decisión" htmlFor={motivoId}>
            <Textarea
              id={motivoId}
              rows={2}
              value={motivo}
              onChange={(event) => setMotivo(event.target.value)}
              placeholder="Por qué se va o no se va a esta licitación"
            />
          </Field>

          <div className="mt-2.5 flex items-center gap-2">
            <p className="text-muted-foreground text-tf-micro flex-1">
              {faltaMotivo ? "El GO y el NO-GO exigen motivo." : "Con el NO-GO, la oportunidad solo puede retirarse."}
            </p>
            <Button size="sm" disabled={!sucio || faltaMotivo || actualizar.isPending} onClick={guardar}>
              Guardar decisión
            </Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-tf-body">
            {pursuit.decision === "pending" ? "Sin decidir todavía." : (pursuit.decision_reason ?? EMPTY)}
          </p>
          <p className="text-muted-foreground text-tf-micro mt-1.5">
            {pursuit.status === "identified" || pursuit.status === "qualifying"
              ? "Se registra al llegar a la fase «Decisión»."
              : "Corregirla ahora se hace en «Editar todos los campos»."}
          </p>
        </>
      )}
    </section>
  );
}
