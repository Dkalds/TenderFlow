"use client";

import * as React from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { numeroDeTexto } from "@/lib/forms/valores";
import { cn } from "@/lib/utils";
import { MOTIVOS_PERDIDA, MOTIVOS_RETIRADA } from "@/lib/motivos-perdida";
import type { Pursuit, PursuitStatus, UpdatePursuitInput } from "@/hooks/use-pursuits";
import type { Resultado } from "../_lib/flujo";

const RESULTADOS: { key: Resultado; etiqueta: string; clase: string }[] = [
  { key: "won", etiqueta: "Ganada", clase: "border-success/50 bg-success/10 text-success" },
  { key: "lost", etiqueta: "Perdida", clase: "border-destructive/50 bg-destructive/10 text-destructive" },
  { key: "withdrawn", etiqueta: "Retirada", clase: "border-warning/50 bg-warning/10 text-warning" },
];

const TODOS: readonly Resultado[] = ["won", "lost", "withdrawn"];

/**
 * Cerrar no es mover.
 *
 * Las otras cinco columnas son un cambio de estado y nada más, así que soltar
 * una tarjeta en ellas basta. «Cerradas» esconde tres resultados distintos y
 * además es donde nace el informe de pérdidas por causa: soltar ahí sin
 * preguntar obligaría a elegir uno por el usuario, y el que se eligiera sería
 * el que ensuciaría el informe.
 *
 * `resultados` son los que la API acepta desde el estado actual
 * (`_lib/flujo.ts`): «Ganada» y «Perdida» solo salen de «Presentada», así que
 * desde cualquier otra fase lo único que se ofrece es retirarla. «Ganada» pide
 * el importe adjudicado y no un motivo: la API exige importe o
 * justificación. «Perdida» y «Retirada» eligen cada una de su lista de causas.
 */
export function DialogoCierre({
  pursuit,
  resultados = TODOS,
  onCancelar,
  onConfirmar,
}: {
  pursuit: Pursuit | null;
  resultados?: readonly Resultado[];
  onCancelar: () => void;
  onConfirmar: (cambios: UpdatePursuitInput & { status: PursuitStatus }) => void;
}) {
  // Sin valor por defecto de conveniencia: «Perdida» y «Precio» son la
  // combinación más frecuente y ponerlas preseleccionadas haría que cerrar sea
  // dar a Aceptar, que es exactamente como se ensucia el informe de pérdidas.
  // Con un único resultado posible no hay nada que elegir, y sí se marca.
  const [resultado, setResultado] = React.useState<Resultado | null>(
    resultados.length === 1 ? resultados[0] : null,
  );
  const [motivo, setMotivo] = React.useState<string>("");
  const [importe, setImporte] = React.useState<string>("");
  const importeId = React.useId();

  if (!pursuit) return null;

  const importeNumero = numeroDeTexto(importe);
  const importeValido = importeNumero != null && importeNumero > 0;
  const listo =
    resultado === "won" ? importeValido : resultado != null && motivo !== "";
  const soloRetirar = resultados.length === 1 && resultados[0] === "withdrawn";
  const opciones = RESULTADOS.filter((opcion) => resultados.includes(opcion.key));
  const motivos = resultado === "withdrawn" ? MOTIVOS_RETIRADA : MOTIVOS_PERDIDA;

  const elegirResultado = (elegido: Resultado) => {
    setResultado(elegido);
    // La lista de causas cambia con el resultado: la elegida puede no estar.
    if (elegido !== resultado) setMotivo("");
  };

  const confirmar = () => {
    if (resultado === "won") {
      onConfirmar({
        status: "won",
        outcome: "won",
        awarded_amount_eur: importeNumero,
        expected_version: pursuit.version,
      });
      return;
    }
    onConfirmar({
      status: resultado as Resultado,
      outcome: resultado === "withdrawn" ? "cancelled" : "lost",
      outcome_reason_code: motivo as UpdatePursuitInput["outcome_reason_code"],
      expected_version: pursuit.version,
    });
  };

  return (
    <Dialog open onOpenChange={(abierto) => (abierto ? undefined : onCancelar())}>
      <DialogContent className="w-[440px] p-5">
        <DialogTitle>{soloRetirar ? "Retirar la oportunidad" : "Cerrar la oportunidad"}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">
          {pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`}
        </DialogDescription>

        {soloRetirar ? (
          <p className="text-muted-foreground mb-4 text-tf-meta">
            «Ganada» y «Perdida» solo se registran desde «Presentada». Desde esta fase, cerrar es
            retirarla.
          </p>
        ) : (
          <fieldset className="mb-4">
            <legend className={cn("mb-1.5", ETIQUETA_CAMPO)}>Resultado</legend>
            <div className="flex gap-1.5">
              {opciones.map((opcion) => (
                <button
                  key={opcion.key}
                  type="button"
                  aria-pressed={resultado === opcion.key}
                  onClick={() => elegirResultado(opcion.key)}
                  className={cn(
                    "tf-pressable h-8 flex-1 rounded-md border text-tf-body font-semibold",
                    resultado === opcion.key
                      ? opcion.clase
                      : "border-input text-muted-foreground hover:text-foreground",
                  )}
                >
                  {opcion.etiqueta}
                </button>
              ))}
            </div>
          </fieldset>
        )}

        {resultado === "won" ? (
          <Field label="Importe adjudicado (€)" htmlFor={importeId} className="mb-4">
            <Input
              id={importeId}
              inputMode="decimal"
              value={importe}
              onChange={(event) => setImporte(event.target.value)}
              placeholder="p. ej. 2080000"
            />
          </Field>
        ) : resultado == null ? null : (
          // Un `<label>` aquí no tendría control nativo que envolver: el
          // disparador de Radix es un botón, así que el nombre accesible va en
          // él y esto es sólo el rótulo visible.
          <div className="mb-4">
            <span className={cn("mb-1.5", ETIQUETA_CAMPO)}>Motivo</span>
            <Select value={motivo} onValueChange={setMotivo}>
              <SelectTrigger aria-label="Motivo del cierre">
                <SelectValue placeholder="Elige un motivo" />
              </SelectTrigger>
              <SelectContent>
                {motivos.map((opcion) => (
                  <SelectItem key={opcion.codigo} value={opcion.codigo}>
                    {opcion.etiqueta}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-muted-foreground mt-1 text-tf-meta">
              {motivos.find((opcion) => opcion.codigo === motivo)?.ayuda}
            </p>
          </div>
        )}

        <div className="flex items-center gap-2">
          <p className="text-muted-foreground flex-1 text-tf-meta">
            {resultado === "won"
              ? "Sin importe, lo ganado no suma en el valor adjudicado."
              : resultado == null
                ? "Elige cómo terminó."
                : `Cuenta en ${resultado === "withdrawn" ? "«Retiradas» " : "«Pérdidas» "}por motivo, en Rendimiento.`}
          </p>
          <Button variant="outline" size="sm" onClick={onCancelar}>
            Cancelar
          </Button>
          {/* «Cerrar» a secas no: la X del diálogo ya se anuncia así, y dos
              botones con el mismo nombre y sentidos opuestos es justo lo que
              oye quien navega con lector de pantalla. */}
          <Button size="sm" disabled={!listo} onClick={confirmar}>
            {soloRetirar ? "Retirar" : "Confirmar cierre"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
