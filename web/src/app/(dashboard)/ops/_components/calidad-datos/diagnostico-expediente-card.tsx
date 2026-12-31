"use client";

/**
 * Qué ha pasado con un expediente: se pega su identificador o su enlace y sale,
 * junto, lo que sabe la ingesta de él.
 *
 * Aquí no se decide nada. Cada bloque enlaza al sitio donde sí: las tres colas de
 * esta misma pantalla, la revisión de empresas, la cola de errores o la ficha.
 */

import { useState } from "react";

import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api-client";
import { useDiagnosticoExpediente } from "../../_hooks/use-diagnostico-expediente";
import { idDeLoPegado } from "../../_lib/expediente-pegado";
import { ResultadoDiagnostico } from "./diagnostico-expediente-resultado";

export function DiagnosticoExpedienteCard() {
  const [texto, setTexto] = useState("");
  const [id, setId] = useState("");
  const { data, isLoading, error, refetch } = useDiagnosticoExpediente(id);
  const noExiste = error instanceof ApiError && error.status === 404;

  return (
    <Panel>
      <PanelTitle as="h2" title="Qué ha pasado con un expediente" />
      <form
        role="search"
        className="flex flex-wrap gap-2"
        onSubmit={(evento) => {
          evento.preventDefault();
          const pedido = idDeLoPegado(texto);
          if (pedido !== id) setId(pedido);
          else if (pedido) void refetch();
        }}
      >
        <Input
          type="search"
          required
          aria-label="Identificador o enlace del expediente"
          placeholder="Pega su identificador o el enlace de su ficha"
          value={texto}
          onChange={(evento) => setTexto(evento.target.value)}
          className="w-full sm:w-96"
        />
        <Button type="submit" variant="outline" className="h-9">
          Buscar
        </Button>
      </form>
      {id === "" ? (
        <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
          De dónde vino, en qué estado están sus documentos y su ficha, si es copia de otro y qué espera decisión.
        </p>
      ) : (
        <div className="mt-4">
          {noExiste ? (
            <PanelEmpty
              size="linea"
              title="No hay ningún expediente con ese identificador"
              hint="El número de expediente no basta, porque varios órganos usan el mismo. Pega el enlace de su ficha."
            />
          ) : error ? (
            <PanelError
              variant="inline"
              title="No se pudo mirar el expediente"
              error={error}
              onRetry={() => void refetch()}
            />
          ) : isLoading || !data ? (
            <Skeleton className="h-[420px] w-full" />
          ) : (
            <ResultadoDiagnostico d={data} />
          )}
        </div>
      )}
    </Panel>
  );
}
