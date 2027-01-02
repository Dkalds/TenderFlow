"use client";

import { Aviso, EnlaceIr } from "@/components/console/panel";
import { alPulsarFicha, rutaFicha } from "@/components/ficha/enlace-ficha";
import type { ConvocatoriaAnterior } from "@/lib/api-types";
import { formatCurrency, formatFechaExpediente, formatNumber } from "@/lib/utils";

const COMO_ACABO: Readonly<Record<ConvocatoriaAnterior["motivo"], string>> = {
  desierto: "quedó desierto",
  desistimiento: "el órgano dejó por desistimiento",
  renuncia: "el órgano dejó por renuncia",
  sin_adjudicar: "acabó sin adjudicar",
  anulada: "se anuló",
};

const IVA: Partial<Record<ConvocatoriaAnterior["importe_tipo"], string>> = {
  sin_iva: " sin IVA",
  con_iva: " con IVA",
};

const dias = (n: number) => `${formatNumber(n)} ${n === 1 ? "día" : "días"}`;

/** «100.000 € sin IVA la anterior, 120.000 € esta»; sin con qué comparar, solo la anterior. */
function presupuesto({ importe, importe_actual: ahora, importe_tipo: base }: ConvocatoriaAnterior): string | null {
  if (importe == null) return null;
  const antes = `${formatCurrency(importe)}${IVA[base] ?? ""}`;
  if (ahora == null) return `${antes} la anterior`;
  return ahora === importe ? `el mismo, ${antes}` : `${antes} la anterior, ${formatCurrency(ahora)} esta`;
}

function plazo({ dias_de_plazo: antes, dias_de_plazo_actual: ahora }: ConvocatoriaAnterior): string | null {
  if (antes == null) return null;
  if (ahora == null) return `${dias(antes)} la anterior`;
  return antes === ahora ? `los mismos ${dias(antes)}` : `${dias(antes)} la anterior, ${dias(ahora)} esta`;
}

/**
 * Que esta licitación parece la segunda convocatoria de otra que no se adjudicó, y qué
 * cambia entre las dos. Dice «parece» y por qué: ninguna fuente publica ese enlace.
 */
export function FichaRelanzamiento({ anterior }: { anterior: ConvocatoriaAnterior | null | undefined }) {
  if (!anterior) return null;
  const cambios = [
    ["Presupuesto", presupuesto(anterior)],
    ["Plazo para presentarse", plazo(anterior)],
  ].filter(([, valor]) => valor);
  return (
    <Aviso
      role="note"
      title={`Parece la segunda convocatoria de un concurso que ${COMO_ACABO[anterior.motivo]}`}
      action={
        <EnlaceIr
          href={rutaFicha(anterior.id_externo)}
          onClick={(evento) => alPulsarFicha(evento, anterior.id_externo)}
        >
          Ver la anterior
        </EnlaceIr>
      }
    >
      {anterior.fecha_publicacion && (
        <p>La anterior se publicó el {formatFechaExpediente(anterior.fecha_publicacion)}.</p>
      )}
      {cambios.map(([rotulo, valor]) => (
        <p key={rotulo}>
          {rotulo}: {valor}.
        </p>
      ))}
      <p className="text-muted-foreground mt-0.5">
        Lo deducimos por el órgano, el título y el presupuesto: el anuncio no dice cuál era.
      </p>
    </Aviso>
  );
}
