"use client";

/**
 * Lo que la caja dice cuando la frase la lee la IA: quién la lee y cómo
 * evitarlo, de qué pregunta se parte y qué filtros salieron de ella. Quitar uno
 * repite la consulta sin volver a la IA.
 */

import { X } from "lucide-react";
import { Aviso, ROTULO_DATO } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { resolverCodigo } from "@/lib/procedimientos";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import { chipsDeFicha, quitarDeFicha, type Ficha } from "../_lib/ficha";

/** Por qué se acabó buscando por palabras. Un atajo («SAP», un expediente) no se explica. */
const CAIDA: Record<string, string> = {
  ia_no_disponible: "La IA no ha respondido: se han buscado tus palabras.",
  presupuesto: "La lectura con IA ha llegado a su límite de uso: se han buscado tus palabras.",
};

interface Props {
  preguntas: PreguntasInvestigador;
  /** No hay nada escrito que buscar. */
  sinTexto: boolean;
  /** La barra tiene un ámbito puesto. */
  hayAmbito: boolean;
  onNueva: () => void;
}

export function InvestigadorLectura({ preguntas, sinTexto, hayAmbito, onNueva }: Props) {
  const { modo, caida, comoPalabras, reintentar, ficha, anteriores, leyendo } = preguntas;
  const enPregunta = modo === "pregunta";
  const motivo = caida && CAIDA[caida];
  return (
    <>
      <div className="text-tf-meta text-muted-foreground mt-3 flex flex-wrap items-center gap-x-2 gap-y-1">
        <span>
          {enPregunta
            ? "La IA lee tu frase y la convierte en filtros."
            : "Estás viendo una búsqueda por palabras. Con «Preguntar», la IA lee la frase."}
        </span>
        <Button type="button" variant="ghost" size="sm" onClick={comoPalabras} disabled={sinTexto}>
          Buscar como palabras
        </Button>
        {enPregunta && hayAmbito && (
          <span>El ámbito de la barra no se aplica a las preguntas: escribe el lugar o las fechas en la frase.</span>
        )}
      </div>
      {motivo && (
        <Aviso
          className="mt-3"
          action={
            <Button type="button" variant="ghost" size="sm" onClick={reintentar}>
              Volver a preguntar
            </Button>
          }
        >
          {motivo}
        </Aviso>
      )}
      {enPregunta && !leyendo && anteriores.length > 0 && (
        <p className="text-tf-meta mt-2">
          <span className={ROTULO_DATO}>Sigue a</span> {anteriores.map((frase) => `«${frase}»`).join(", ")}
        </p>
      )}
      {enPregunta && ficha && <Entendido ficha={ficha} preguntas={preguntas} onNueva={onNueva} />}
    </>
  );
}

function Entendido({ ficha, preguntas, onNueva }: { ficha: Ficha } & Pick<Props, "preguntas" | "onNueva">) {
  const { data: meta } = useMetaFilters(Boolean(ficha.procedimiento?.length));
  const chips = chipsDeFicha(ficha, (codigo) => resolverCodigo(meta, "procedimiento", codigo)?.etiqueta ?? codigo);
  const { respuesta, error } = preguntas;
  const organismos = respuesta?.organismos ?? [];
  // Un fallo o un «eso no se publica» no salen de estos filtros: son los de la pregunta anterior.
  const deAntes = respuesta ? respuesta.salida !== "resultado" : error != null;
  return (
    <div className="border-divider mt-3 border-t pt-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className={ROTULO_DATO}>{deAntes ? "Siguen puestos" : "He entendido"}</span>
        {chips.length === 0 && <span className="text-tf-meta">Todos los contratos, sin filtros</span>}
        {chips.map((chip) => (
          <Button
            key={chip.campos.join()}
            type="button"
            variant="tinted"
            size="sm"
            onClick={() => preguntas.corregir(quitarDeFicha(ficha, chip))}
            aria-label={`Quitar el filtro «${chip.texto.replace(/\u00a0/g, " ")}»`}
            className="max-w-full"
          >
            <span className="truncate">{chip.texto}</span>
            <X aria-hidden="true" />
          </Button>
        ))}
      </div>
      {organismos.length > 0 && (
        <details className="text-tf-meta mt-2">
          <summary className="text-muted-foreground hover:text-foreground w-fit cursor-pointer rounded-sm select-none">
            {organismos.length === 1 ? "1 organismo incluido" : `${organismos.length} organismos incluidos`}
          </summary>
          <ul className="mt-1.5 max-h-60 gap-x-6 overflow-y-auto sm:columns-2">
            {organismos.map((organismo) => (
              <li key={organismo} className="py-0.5">
                {organismo}
              </li>
            ))}
          </ul>
        </details>
      )}
      <div className="text-tf-meta text-muted-foreground mt-2 flex flex-wrap items-center gap-x-2 gap-y-1">
        <span>«¿Y en Madrid?» afina estos filtros; «contratos de Oracle» empieza de cero.</span>
        <Button type="button" variant="ghost" size="sm" onClick={onNueva}>
          Nueva pregunta
        </Button>
      </div>
    </div>
  );
}
