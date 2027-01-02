"use client";

import * as React from "react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CamposFechasCierre } from "@/components/pursuits/campos-fechas-cierre";
import {
  cambiosDeFechas,
  errorDeFechas,
  fechasGuardadas,
  fechasPropuestas,
  type FechasCierre,
} from "@/lib/fechas-cierre";
import { importeDeTexto } from "@/lib/forms/valores";
import { cn, diaISO } from "@/lib/utils";
import { CamposRetirada } from "@/components/pursuits/campos-retirada";
import { cambioDeRetirada, type CausaRetirada } from "@/components/pursuits/selector-causa";
import { MOTIVOS_PERDIDA, type MotivoPerdida } from "@/lib/motivos-perdida";
import { usePursuit, type Pursuit, type PursuitStatus, type UpdatePursuitInput } from "@/hooks/use-pursuits";
import type { Resultado } from "../_lib/flujo";
import { dondeSigue } from "../_lib/foco";

const RESULTADOS: { key: Resultado; etiqueta: string; clase: string }[] = [
  { key: "won", etiqueta: "Ganada", clase: "border-success/50 bg-success/10 text-success" },
  { key: "lost", etiqueta: "Perdida", clase: "border-destructive/50 bg-destructive/10 text-destructive" },
  { key: "withdrawn", etiqueta: "Retirada", clase: "border-warning/50 bg-warning/10 text-warning" },
];

const TODOS: readonly Resultado[] = ["won", "lost", "withdrawn"];

/**
 * El cierre desde el tablero. Sus tarjetas son filas del listado, que no traen
 * la adjudicación publicada: se pide el detalle al abrir, o el cierre
 * propondría hoy teniendo la fecha buena. Si el detalle falla se cierra igual,
 * con la fecha a mano.
 */
export function DialogoCierreTablero(
  props: Omit<React.ComponentProps<typeof DialogoCierre>, "pursuit" | "buscandoAdjudicacion"> & {
    pursuit: Pursuit;
  },
) {
  const detalle = usePursuit(String(props.pursuit.id));
  return (
    <DialogoCierre
      {...props}
      pursuit={{ ...props.pursuit, adjudicacion: detalle.data?.adjudicacion }}
      buscandoAdjudicacion={detalle.isPending}
    />
  );
}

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
 *
 * Las dos primeras llevan también cuándo se presentó y cuándo se resolvió, con
 * una propuesta: el resultado cuenta en Dirección el día en que pasó, no el día
 * en que se registra.
 */
export function DialogoCierre({
  pursuit,
  resultados = TODOS,
  buscandoAdjudicacion = false,
  onCancelar,
  onConfirmar,
}: {
  pursuit: Pursuit | null;
  resultados?: readonly Resultado[];
  /** Todavía no se sabe si hay adjudicación publicada: la fecha propuesta puede cambiar. */
  buscandoAdjudicacion?: boolean;
  onCancelar: () => void;
  onConfirmar: (cambios: UpdatePursuitInput & { status: PursuitStatus }) => void;
}) {
  // Sin valor por defecto de conveniencia: «Perdida» y «Precio» son la
  // combinación más frecuente y ponerlas preseleccionadas haría que cerrar sea
  // dar a Aceptar, que es exactamente como se ensucia el informe de pérdidas.
  // Con un único resultado posible no hay nada que elegir, y sí se marca.
  const [resultado, setResultado] = React.useState<Resultado | null>(resultados.length === 1 ? resultados[0] : null);
  const [motivo, setMotivo] = React.useState<MotivoPerdida | "">("");
  const [causa, setCausa] = React.useState<CausaRetirada | null>(null);
  const [nota, setNota] = React.useState("");
  const [importe, setImporte] = React.useState<string>("");
  const [fechasEditadas, setFechasEditadas] = React.useState<Partial<FechasCierre>>({});
  const importeId = React.useId();

  if (!pursuit) return null;

  const hoy = diaISO();
  const fechas = { ...fechasPropuestas(pursuit, hoy), ...fechasEditadas };
  // Una retirada no tiene fecha que averiguar: se retira cuando se decide.
  const conFechas = resultado === "won" || resultado === "lost";
  const guardadas = fechasGuardadas(pursuit);
  const errorFechas = conFechas ? errorDeFechas(fechas, guardadas, hoy) : null;
  const cambiosFechas = conFechas ? cambiosDeFechas(fechas, { ...guardadas, cierre: hoy }) : {};
  const importeNumero = importeDeTexto(importe);
  const importeValido = importeNumero != null && importeNumero > 0;
  const listo =
    errorFechas === null &&
    !(conFechas && buscandoAdjudicacion) &&
    (resultado === "won" ? importeValido : resultado === "withdrawn" ? causa !== null : motivo !== "");
  const soloRetirar = resultados.length === 1 && resultados[0] === "withdrawn";
  const opciones = RESULTADOS.filter((opcion) => resultados.includes(opcion.key));

  const confirmar = () => {
    if (resultado === "withdrawn") {
      if (causa) onConfirmar(cambioDeRetirada({ codigo: causa, nota }, pursuit.version));
      return;
    }
    if (resultado === "won") {
      onConfirmar({
        status: "won",
        outcome: "won",
        awarded_amount_eur: importeNumero,
        ...cambiosFechas,
        expected_version: pursuit.version,
      });
      return;
    }
    if (!motivo) return;
    onConfirmar({
      status: "lost",
      outcome: "lost",
      outcome_reason_code: motivo,
      ...cambiosFechas,
      expected_version: pursuit.version,
    });
  };

  return (
    <Dialog open onOpenChange={(abierto) => (abierto ? undefined : onCancelar())}>
      <DialogContent sinOrigen={() => dondeSigue(pursuit.id)} className="w-[440px] max-w-[calc(100vw-2rem)] p-5">
        <DialogTitle>{soloRetirar ? "Retirar la oportunidad" : "Cerrar la oportunidad"}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">
          {pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`}
        </DialogDescription>

        {soloRetirar ? (
          <p className="text-muted-foreground text-tf-meta mb-4">
            «Ganada» y «Perdida» solo se registran desde «Presentada». Desde esta fase, cerrar es retirarla.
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
                  onClick={() => setResultado(opcion.key)}
                  className={cn(
                    "tf-pressable text-tf-body h-8 flex-1 rounded-md border font-semibold",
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
        ) : resultado === "withdrawn" ? (
          <CamposRetirada
            className="mb-4"
            codigo={causa}
            nota={nota}
            onCambiar={(cambio) => {
              if (cambio.codigo) setCausa(cambio.codigo);
              if (cambio.nota !== undefined) setNota(cambio.nota);
            }}
          />
        ) : resultado == null ? null : (
          // Un `<label>` aquí no tendría control nativo que envolver: el
          // disparador de Radix es un botón, así que el nombre accesible va en
          // él y esto es sólo el rótulo visible.
          <div className="mb-4">
            <span className={cn("mb-1.5", ETIQUETA_CAMPO)}>Motivo</span>
            <Select value={motivo} onValueChange={(valor) => setMotivo(valor as MotivoPerdida)}>
              <SelectTrigger aria-label="Motivo del cierre">
                <SelectValue placeholder="Elige un motivo" />
              </SelectTrigger>
              <SelectContent>
                {MOTIVOS_PERDIDA.map((opcion) => (
                  <SelectItem key={opcion.codigo} value={opcion.codigo}>
                    {opcion.etiqueta}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-muted-foreground text-tf-meta mt-1">
              {MOTIVOS_PERDIDA.find((opcion) => opcion.codigo === motivo)?.ayuda}
            </p>
          </div>
        )}

        {conFechas ? (
          <CamposFechasCierre
            className="mb-4"
            fechas={fechas}
            error={errorFechas}
            publicada={pursuit.adjudicacion?.fecha_adjudicacion != null}
            onCambiar={(cambio) => setFechasEditadas((previas) => ({ ...previas, ...cambio }))}
          />
        ) : null}

        <div className="flex items-center gap-2">
          <p className="text-muted-foreground text-tf-meta flex-1">
            {conFechas && buscandoAdjudicacion
              ? "Buscando la adjudicación publicada…"
              : resultado === "won"
                ? "Sin importe, lo ganado no suma en el valor adjudicado."
                : resultado == null
                  ? "Elige cómo terminó."
                  : `El motivo cuenta en «${resultado === "withdrawn" ? "Por qué te retiras" : "Por qué pierdes"}», en Resultados.`}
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
