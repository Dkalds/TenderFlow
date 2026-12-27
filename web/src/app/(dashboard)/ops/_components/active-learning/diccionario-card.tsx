"use client";

/**
 * Diccionario de tecnologías: qué palabras hacen entrar un expediente y en qué
 * tecnología lo ponen. La API lo dejaba editar desde hacía meses y ninguna
 * pantalla lo ofrecía.
 *
 * - **Añadir pasa por el impacto.** Una palabra demasiado común mete miles de
 *   expedientes ajenos en el radar de todos: antes de guardar se enseña en
 *   cuántos de los guardados aparece. Es una pista y no el total, porque lo que
 *   hoy se descarta al entrar no está en la base; el aviso lo dice.
 * - **Retirar se confirma** y no borra: volver a añadirla la recupera.
 * - **Sin lista propia** rige la de serie, y para editarla primero se copia.
 *   Las palabras que se añaden solas sí se pueden retirar sin copiar nada.
 */

import { X } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

import { Aviso, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useTaxonomiaTecnologias } from "@/hooks/use-feedback";
import { formatNumber } from "@/lib/utils";
import {
  useAnadirTermino,
  useDiccionario,
  useImpactoTermino,
  useRetirarTermino,
  useSembrarDiccionario,
  type Diccionario,
} from "../../_hooks/use-diccionario";

/** Los límites que valida la API (`KeywordIn`). */
const MIN_LETRAS = 2;
const MAX_LETRAS = 120;

export function DiccionarioCard() {
  const diccionario = useDiccionario();
  const taxonomia = useTaxonomiaTecnologias();
  const sembrar = useSembrarDiccionario();
  const { data } = diccionario;
  const deSerie = data?.fuente === "semilla";

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Diccionario de tecnologías"
        hint={
          data
            ? `${formatNumber(data.keywords)} palabras en ${formatNumber(data.tecnologias)} tecnologías`
            : undefined
        }
        actions={
          data && !deSerie ? (
            <Button variant="ghost" size="sm" disabled={sembrar.isPending} onClick={() => sembrar.mutate()}>
              Añadir las de serie que falten
            </Button>
          ) : null
        }
      />
      <p className="mb-3 max-w-prose text-tf-meta text-muted-foreground">
        Las palabras que hacen que un expediente entre y la tecnología que se le asigna. Los cambios valen para lo que
        llegue a partir de ahora.
      </p>
      {diccionario.error ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar el diccionario"
          error={diccionario.error}
          onRetry={() => void diccionario.refetch()}
        />
      ) : !data ? (
        <Skeleton className="h-24 w-full" />
      ) : deSerie ? (
        <div className="space-y-4">
          <Aviso tone="info" title="Está en uso la lista de serie">
            <p className="mb-2">Para cambiarla, crea primero una copia editable con las mismas palabras.</p>
            <Button size="sm" variant="outline" disabled={sembrar.isPending} onClick={() => sembrar.mutate()}>
              {sembrar.isPending ? "Copiando…" : "Crear copia editable"}
            </Button>
          </Aviso>
          {/* Sin copia, lo único guardado son las palabras que se añaden solas. */}
          {data.items.length > 0 && (
            <div>
              <p className="mb-2 max-w-prose text-tf-meta text-muted-foreground">
                Palabras que se han añadido solas a la lista de serie. La que retires no se vuelve a añadir sola.
              </p>
              <ListaPalabras
                items={data.items}
                etiqueta="Palabras añadidas solas"
                nombreDe={(codigo) => taxonomia.data?.etiquetas.find((e) => e.codigo === codigo)?.etiqueta ?? codigo}
              />
            </div>
          )}
        </div>
      ) : taxonomia.error ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar la lista de tecnologías"
          error={taxonomia.error}
          onRetry={() => void taxonomia.refetch()}
        />
      ) : !taxonomia.data ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        <Editor items={data.items} etiquetas={taxonomia.data.etiquetas} />
      )}
    </Panel>
  );
}

function Editor({
  items,
  etiquetas,
}: {
  items: NonNullable<ReturnType<typeof useDiccionario>["data"]>["items"];
  etiquetas: NonNullable<ReturnType<typeof useTaxonomiaTecnologias>["data"]>["etiquetas"];
}) {
  const [elegida, setElegida] = useState(etiquetas[0]?.codigo ?? "");
  const [texto, setTexto] = useState("");
  const [error, setError] = useState<string | null>(null);
  const impacto = useImpactoTermino();
  const anadir = useAnadirTermino();

  const nombre = etiquetas.find((e) => e.codigo === elegida)?.etiqueta ?? elegida;
  const propias = useMemo(
    () =>
      items
        .filter((i) => i.tecnologia === elegida)
        .sort((a, b) => a.keyword.localeCompare(b.keyword, "es")),
    [items, elegida],
  );
  const medido = impacto.data;

  const limpiar = () => {
    setError(null);
    impacto.reset();
  };

  const medir = (evento: FormEvent) => {
    evento.preventDefault();
    const palabra = texto.trim();
    if (palabra.length < MIN_LETRAS) return setError(`Escribe al menos ${MIN_LETRAS} letras.`);
    if (propias.some((p) => p.keyword.toLowerCase() === palabra.toLowerCase())) {
      return setError(`Ya está en ${nombre}.`);
    }
    limpiar();
    impacto.mutate(palabra);
  };

  return (
    <div className="space-y-4">
      <form onSubmit={medir} className="flex flex-wrap items-start gap-3">
        <Field label="Tecnología" htmlFor="diccionario-tecnologia" className="w-full sm:w-64">
          <Select
            value={elegida}
            onValueChange={(codigo) => {
              setElegida(codigo);
              limpiar();
            }}
          >
            <SelectTrigger id="diccionario-tecnologia">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {etiquetas.map((e) => (
                <SelectItem key={e.codigo} value={e.codigo}>
                  {e.etiqueta}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <Field label="Palabra nueva" htmlFor="diccionario-palabra" error={error} className="w-full sm:w-64">
          <Input
            id="diccionario-palabra"
            value={texto}
            maxLength={MAX_LETRAS}
            autoComplete="off"
            onChange={(e) => {
              setTexto(e.target.value);
              // El impacto era de la palabra anterior: se vuelve a medir.
              limpiar();
            }}
          />
        </Field>
        {/* A la altura del control, no de la etiqueta. */}
        <Button type="submit" variant="outline" disabled={impacto.isPending || !texto.trim()} className="sm:mt-[22px]">
          {impacto.isPending ? "Midiendo…" : "Ver impacto"}
        </Button>
      </form>

      {medido && (
        <Aviso
          tone="info"
          title={`«${medido.keyword}» aparece en ${formatNumber(medido.expedientes_nuevos)} ${
            medido.expedientes_nuevos === 1 ? "expediente guardado" : "expedientes guardados"
          } sin tecnología, de los últimos ${formatNumber(medido.dias)} días`}
        >
          <p className="mb-2">
            Cuenta también cuando forma parte de otra palabra. Faltan los que hoy se descartan al
            entrar: con una palabra común pueden ser muchos más.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={anadir.isPending}
              onClick={() =>
                anadir.mutate(
                  { tecnologia: elegida, keyword: medido.keyword },
                  {
                    onSuccess: () => {
                      setTexto("");
                      limpiar();
                    },
                  },
                )
              }
            >
              Añadir a {nombre}
            </Button>
            <Button size="sm" variant="ghost" onClick={limpiar}>
              Cancelar
            </Button>
          </div>
        </Aviso>
      )}

      {propias.length === 0 ? (
        <p className="text-tf-body text-muted-foreground">{nombre} no tiene ninguna palabra.</p>
      ) : (
        // Con `key`, cambiar de tecnología olvida la confirmación a medias.
        <ListaPalabras key={elegida} items={propias} etiqueta={`Palabras de ${nombre}`} />
      )}
    </div>
  );
}

/** Las palabras como fichas; retirar una se confirma en su sitio. */
function ListaPalabras({
  items,
  etiqueta,
  nombreDe,
}: {
  items: Diccionario["items"];
  etiqueta: string;
  /** Con palabras de varias tecnologías, cada ficha dice la suya. */
  nombreDe?: (codigo: string) => string;
}) {
  const [retirando, setRetirando] = useState<string | null>(null);
  const retirar = useRetirarTermino();

  return (
    <ul className="flex flex-wrap gap-1.5" aria-label={etiqueta}>
      {items.map(({ tecnologia, keyword }) => {
        const clave = `${tecnologia}:${keyword}`;
        const nombre = nombreDe?.(tecnologia);
        const detalle = nombre ? ` (${nombre})` : "";
        return retirando === clave ? (
          <li key={clave} className="flex flex-wrap items-center gap-1.5">
            <span className="text-tf-meta">
              ¿Retirar «{keyword}»{detalle}?
            </span>
            <Button
              size="sm"
              variant="destructive"
              disabled={retirar.isPending}
              onClick={() => retirar.mutate({ tecnologia, keyword }, { onSettled: () => setRetirando(null) })}
            >
              Sí, retirar
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setRetirando(null)}>
              Cancelar
            </Button>
          </li>
        ) : (
          <li key={clave}>
            <button
              type="button"
              aria-label={`Retirar ${keyword}${detalle}`}
              onClick={() => setRetirando(clave)}
              className="inline-flex min-h-6 items-center gap-1 rounded-md border border-border px-2 py-0.5 text-left text-tf-meta transition-colors duration-140 ease-out hover:border-destructive/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {keyword}
              {nombre && <span className="text-muted-foreground">{nombre}</span>}
              <X aria-hidden="true" className="size-3 text-muted-foreground" />
            </button>
          </li>
        );
      })}
    </ul>
  );
}
