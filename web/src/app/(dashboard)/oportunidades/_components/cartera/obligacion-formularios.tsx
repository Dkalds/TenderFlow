"use client";

/**
 * Los tres formularios de las obligaciones de un contrato: añadir una a mano,
 * fechar la próxima revisión y registrar (o corregir) una revisión.
 *
 * El fallo de la API lo dice el aviso global de la mutación; aquí solo se marca
 * lo que está mal escrito, junto a su campo.
 */
import * as React from "react";
import { Segmented } from "@/components/console/panel";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import type { Obligacion, ObligacionNueva, Revision, RevisionNueva } from "@/hooks/use-obligaciones";
import { diaISO } from "@/lib/utils";
import {
  AccionesFormulario,
  CampoImporte,
  CamposProxima,
  type Proxima,
  proximaAEnviar,
  SIN_PROXIMA,
  useImporte,
} from "./obligacion-campos";
import { TIPO_OBLIGACION } from "./obligacion-texto";

export function FormularioProxima({
  obligacion,
  guardando,
  onGuardar,
  onCancelar,
}: {
  obligacion: Obligacion;
  guardando: boolean;
  onGuardar: (proxima: Proxima) => void;
  onCancelar: () => void;
}) {
  const [proxima, setProxima] = React.useState<Proxima>({
    proxima_revision: obligacion.proxima_revision ?? null,
    responsable_user_id: obligacion.responsable_user_id ?? null,
  });
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        onGuardar(proxima);
      }}
    >
      <CamposProxima valor={proxima} onChange={setProxima} />
      <AccionesFormulario
        guardando={guardando}
        etiqueta="Guardar fecha"
        onCancelar={onCancelar}
        disabled={!proxima.proxima_revision}
      />
    </form>
  );
}

export function FormularioRevision({
  corrige,
  responsable,
  guardando,
  onGuardar,
  onCancelar,
}: {
  /** La revisión que se corrige; sin ella, se registra una nueva. */
  corrige?: Revision;
  /** Quién la lleva ahora: la siguiente sigue siendo suya salvo que se cambie. */
  responsable?: number | null;
  guardando: boolean;
  onGuardar: (revision: RevisionNueva) => void;
  onCancelar: () => void;
}) {
  const [fecha, setFecha] = React.useState(corrige?.fecha ?? diaISO());
  // Sin resultado marcado: con «Cumple» puesto, registrar sería dar a Guardar.
  const [resultado, setResultado] = React.useState<"si" | "no" | "">(
    corrige ? (corrige.cumple ? "si" : "no") : "",
  );
  const [nota, setNota] = React.useState(corrige?.nota ?? "");
  const importe = useImporte(corrige?.penalizacion_eur);
  const [proxima, setProxima] = React.useState<Proxima>({
    proxima_revision: null,
    responsable_user_id: responsable ?? null,
  });
  const fechaId = React.useId();
  const notaId = React.useId();

  const enviar = (event: React.FormEvent) => {
    event.preventDefault();
    const penalizacion = resultado === "no" ? importe.leer() : null;
    if (penalizacion === undefined) return;
    onGuardar({
      fecha,
      cumple: resultado === "si",
      nota: nota.trim() || null,
      penalizacion_eur: penalizacion,
      corrige: corrige?.id ?? null,
      ...proximaAEnviar(proxima),
    });
  };

  return (
    <form className="space-y-3" onSubmit={enviar}>
      <Segmented
        aria-label="Resultado de la revisión"
        value={resultado}
        onChange={setResultado}
        options={[
          { value: "si", label: "Cumple" },
          { value: "no", label: "No cumple" },
        ]}
      />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Fecha de la revisión" htmlFor={fechaId}>
          <Input
            id={fechaId}
            type="date"
            required
            max={diaISO()}
            value={fecha}
            onChange={(event) => setFecha(event.target.value)}
          />
        </Field>
        {resultado === "no" && (
          <CampoImporte label="Penalización (€)" hint="Si la hubo." importe={importe} />
        )}
      </div>
      <Field label="Nota" htmlFor={notaId}>
        <Textarea
          id={notaId}
          rows={2}
          maxLength={2000}
          value={nota}
          onChange={(event) => setNota(event.target.value)}
        />
      </Field>
      {!corrige && (
        <CamposProxima valor={proxima} onChange={setProxima} hint="Aparece en la agenda." />
      )}
      <AccionesFormulario
        guardando={guardando}
        etiqueta={corrige ? "Guardar corrección" : "Guardar revisión"}
        onCancelar={onCancelar}
        disabled={!resultado || !fecha}
      />
    </form>
  );
}

export function FormularioObligacion({
  guardando,
  onGuardar,
  onCancelar,
}: {
  guardando: boolean;
  onGuardar: (obligacion: ObligacionNueva) => void;
  onCancelar: () => void;
}) {
  const [tipo, setTipo] = React.useState<Obligacion["tipo"]>("otra");
  const [titulo, setTitulo] = React.useState("");
  const [detalle, setDetalle] = React.useState("");
  const importe = useImporte();
  const [proxima, setProxima] = React.useState(SIN_PROXIMA);
  const tituloId = React.useId();
  const tipoId = React.useId();
  const detalleId = React.useId();

  const enviar = (event: React.FormEvent) => {
    event.preventDefault();
    const importeEur = importe.leer();
    if (importeEur === undefined) return;
    onGuardar({
      tipo,
      titulo: titulo.trim(),
      detalle: detalle.trim() || null,
      importe_eur: importeEur,
      ...proximaAEnviar(proxima),
    });
  };

  return (
    <form className="space-y-3" onSubmit={enviar}>
      <Field label="Obligación" htmlFor={tituloId}>
        <Input
          id={tituloId}
          value={titulo}
          maxLength={300}
          onChange={(event) => setTitulo(event.target.value)}
          placeholder="p. ej. Informe trimestral de seguimiento"
        />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Tipo" htmlFor={tipoId}>
          <Select value={tipo} onValueChange={(valor) => setTipo(valor as Obligacion["tipo"])}>
            <SelectTrigger id={tipoId}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(TIPO_OBLIGACION).map(([valor, etiqueta]) => (
                <SelectItem key={valor} value={valor}>
                  {etiqueta}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <CampoImporte label="Importe (€)" hint="Si lo tiene." importe={importe} />
      </div>
      <Field label="Qué exige" htmlFor={detalleId}>
        <Textarea
          id={detalleId}
          rows={2}
          maxLength={2000}
          value={detalle}
          onChange={(event) => setDetalle(event.target.value)}
        />
      </Field>
      <CamposProxima valor={proxima} onChange={setProxima} hint="Aparece en la agenda." />
      <AccionesFormulario
        guardando={guardando}
        etiqueta="Añadir obligación"
        onCancelar={onCancelar}
        disabled={!titulo.trim()}
      />
    </form>
  );
}
