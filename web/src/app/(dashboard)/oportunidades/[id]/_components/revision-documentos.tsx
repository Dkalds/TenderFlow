"use client";

import { useState } from "react";
import { Input } from "@/components/ui/input";
import type { OrganizationMember } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCurrency, formatDateTime, formatNumber } from "@/lib/utils";

type Control = Schemas["ControlOferta"];

export const ETIQUETA = "text-tf-meta block min-w-0 space-y-1 font-medium";
// Casillas nativas y no el `Checkbox` de la casa: el formulario se lee con `FormData`.
export const CASILLA = "accent-primary h-4 w-4 flex-none";
export const SELECTOR = "border-input bg-card text-tf-body h-9 w-full rounded-md border px-2 font-normal max-md:h-11";

export function ListaRevision({ titulo, items, bloquea }: { titulo: string; items: string[]; bloquea?: boolean }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h4 className={cn("font-medium", bloquea && "text-destructive")}>{titulo}</h4>
      <ul className={cn("list-disc pl-5", !bloquea && "text-muted-foreground")}>
        {items.map((item, i) => (
          <li key={`${i}-${item}`}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function vigencia(a: Schemas["AdjuntoRevision"]) {
  if (a.caducado) return `Caducado el ${a.vigente_hasta}`;
  return a.vigente_hasta ? `Vence ${a.vigente_hasta}` : "Sin vigencia declarada";
}

export function Documento({
  nombre,
  titulo,
  control,
  clave,
}: {
  nombre?: "oferta_id" | "justificante_id";
  titulo: string;
  control: Control;
  clave?: string;
}) {
  const ultima = control.historial[0];
  const elegido = nombre ? ultima?.[nombre] : clave && ultima?.evidencias?.[clave];
  return (
    <label className={ETIQUETA}>
      {titulo}
      <select className={SELECTOR} name={nombre ?? `evidencia:${clave}`} defaultValue={elegido ?? ""}>
        <option value="">Sin vincular</option>
        {control.adjuntos.map((a) => (
          <option key={a.id} value={a.id}>
            {a.nombre} · #{a.id}
            {clave && ` · ${vigencia(a)}`}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Matriz({ control }: { control: Control }) {
  const ultima = control.historial[0];
  const requisitos = (control.requisitos ?? []).toSorted((a, b) => a.sobre.localeCompare(b.sobre));
  if (!requisitos.length) return null;
  const informe = requisitos.map((item) => {
    const archivo = control.adjuntos.find((a) => a.id === ultima?.evidencias?.[item.clave]);
    return [
      `${item.sobre} · ${item.nombre} · ${item.listo ? "Listo" : item.revisar ? "Revalidar" : "Pendiente"}`,
      item.descripcion,
      `Responsable: ${item.responsable_name ?? "Sin asignar"} · ${item.tarea_vence ?? "Sin fecha"}`,
      `Evidencia: ${archivo ? `#${archivo.id} ${archivo.nombre} · ${vigencia(archivo)}` : "Sin vincular"}`,
      ...(item.origen ?? []).map((c) => `Documento ${c.documento_id}, p. ${c.page_number}: ${c.quote}`),
    ].join("\n");
  });
  return (
    <details>
      <summary className="cursor-pointer py-2 font-medium">
        Requisitos y evidencias por sobre ({requisitos.length})
      </summary>
      <a
        className="text-primary underline"
        download={`matriz-r${control.revision}.txt`}
        href={`data:text/plain;charset=utf-8,${encodeURIComponent(`Kit actual · vínculos guardados en revisión ${control.revision}\n\n${informe.join("\n\n")}`)}`}
      >
        Descargar matriz con vínculos guardados
      </a>
      <ul className="divide-divider divide-y">
        {requisitos.map((item) => (
          <li key={item.clave} className="space-y-1 py-2 break-words">
            <Documento
              control={control}
              clave={item.clave}
              titulo={`${item.sobre.replace("_", " ").toUpperCase()} · ${item.nombre} · ${item.listo ? "Listo" : item.revisar ? "Revalidar" : "Pendiente"}`}
            />
            <p>
              {item.responsable_name ?? "Sin asignar"} · {item.tarea_vence ?? "Sin fecha"}
            </p>
            {item.descripcion && <p>{item.descripcion}</p>}
            {item.origen?.map((c, i) => (
              <blockquote key={i} className="text-muted-foreground">
                Doc. {c.documento_id}, p. {c.page_number}
                {c.ocr && " (OCR)"}: «{c.quote}»
              </blockquote>
            ))}
          </li>
        ))}
      </ul>
    </details>
  );
}

export function Escenario({ dato }: { dato: Schemas["EscenarioComite"] }) {
  const { supuesto, puntos } = dato;
  const propia = puntos.escenarios?.[0];
  return (
    <div className="tf-tnum space-y-1">
      <p>
        Baja propia {formatNumber(supuesto.baja_pct)} % frente a {formatNumber(supuesto.rival_pct)} % del rival con{" "}
        {formatNumber(supuesto.tecnica_rival)} puntos técnicos supuestos.
        {supuesto.media_pct != null && ` Baja media: ${formatNumber(supuesto.media_pct)} %.`}
      </p>
      <p>
        {dato.precio_eur == null ? "Sin presupuesto comparable" : `Precio sin IVA: ${formatCurrency(dato.precio_eur)}`}
        {dato.margen_eur != null ? ` · Margen: ${formatCurrency(dato.margen_eur)}` : " · Sin margen calculable"}
      </p>
      {dato.margen_eur != null && dato.margen_eur < 0 && (
        <p className="text-destructive">No cubre los costes de ejecución.</p>
      )}
      {dato.tecnica_para_empatar == null || !propia ? (
        <p>Sin fórmula única y calculable. Revisa el criterio de precio.</p>
      ) : (
        <p>
          {formatNumber(propia.puntos)} puntos económicos
          {puntos.peso_de_ted
            ? " (peso TED)"
            : puntos.puntos_precio_origen === "peso_precio"
              ? " (peso del anuncio)"
              : " (pliego)"}
          . Para igualar o superar al rival necesitas al menos {formatNumber(dato.tecnica_para_empatar)} puntos
          técnicos. Comprueba el máximo del pliego.
        </p>
      )}
      {propia?.temeraria && <p className="text-warning">La baja supera el umbral de temeridad.</p>}
      {puntos.temeridad_sobre_media && puntos.baja_media == null && (
        <p>Falta la baja media para evaluar la temeridad.</p>
      )}
    </div>
  );
}

export function HistorialRevisiones({ control, miembros }: { control: Control; miembros: OrganizationMember[] }) {
  // El número distingue dos archivos con el mismo nombre, como en los selectores.
  const archivo = (id: number) =>
    `${control.adjuntos.find((a) => a.id === id)?.nombre ?? "archivo no disponible"} · #${id}`;
  // La clave es «índice:nombre-normalizado»: nombra al requisito que ya salió del kit.
  const requisito = (clave: string) =>
    control.requisitos?.find((item) => item.clave === clave)?.nombre ?? clave.replace(/^\d+:/, "").replaceAll("-", " ");
  return (
    <details>
      <summary className="cursor-pointer">Historial de revisiones · últimas {control.historial.length}</summary>
      <ol className="divide-divider divide-y">
        {control.historial.map((r) => (
          <li key={r.revision} className="py-2 break-words">
            #{r.revision} · {formatDateTime(r.created_at)} ·{" "}
            {r.confirmada
              ? r.segunda
                ? "Segunda validación"
                : r.doble
                  ? "Primera validación"
                  : "Confirmada"
              : "Borrador"}
            {" · "}
            {miembros.find((m) => m.user_id === r.actor_user_id)?.display_name ?? "Sin nombre"}
            {r.firma ? " · firma comprobada" : " · firma sin verificar"}
            {r.oferta_id && ` · oferta: ${archivo(r.oferta_id)}`}
            {r.justificante_id && ` · justificante: ${archivo(r.justificante_id)}`}
            {r.excepcion && <p>Excepción: {r.excepcion}</p>}
            {Object.entries(r.evidencias ?? {}).map(([clave, adjunto]) => (
              <p key={clave}>{`${requisito(clave)}: ${archivo(adjunto)}`}</p>
            ))}
            {r.escenario && <Escenario dato={r.escenario} />}
          </li>
        ))}
      </ol>
    </details>
  );
}

const campos = [
  ["baja_pct", "Baja propia (%)"],
  ["rival_pct", "Baja rival (%)"],
  ["tecnica_rival", "Técnica rival (puntos)"],
  ["media_pct", "Baja media opcional (%)"],
] as const;

export function SupuestoComite({ supuesto }: { supuesto?: Schemas["SupuestoComite"] }) {
  const [activo, setActivo] = useState(Boolean(supuesto));
  return (
    <>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          aria-label="Simular y guardar un escenario de comité"
          className={CASILLA}
          checked={activo}
          onChange={(e) => setActivo(e.target.checked)}
        />
        Simular y guardar un escenario de comité
      </label>
      {activo && (
        <div className="grid gap-4 sm:grid-cols-2">
          {campos.map(([campo, titulo]) => (
            <label key={campo} htmlFor={`comite-${campo}`} className={ETIQUETA}>
              {titulo}
              <Input
                id={`comite-${campo}`}
                name={campo}
                type="number"
                min="0"
                max={campo === "tecnica_rival" ? 1000 : 100}
                step="0.01"
                required={campo !== "media_pct"}
                defaultValue={supuesto?.[campo] ?? ""}
              />
            </label>
          ))}
          <p className="text-muted-foreground sm:col-span-2">
            Guarda el borrador para comparar con las revisiones anteriores. No cambia el precio ofertado. Verifica que
            la fórmula del expediente aplica a tu lote.
          </p>
        </div>
      )}
    </>
  );
}
