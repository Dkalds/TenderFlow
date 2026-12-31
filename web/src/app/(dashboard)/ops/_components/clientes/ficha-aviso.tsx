"use client";

import { useId, useState } from "react";
import { PanelError } from "@/components/console/panel";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, formatDateTime } from "@/lib/utils";
import { useAvisoDeExpediente, type AvisoDeExpediente } from "../../_hooks/use-ficha-usuario";
import { idDeLoPegado } from "../../_lib/expediente-pegado";

/** «Era para mí y no me avisasteis»: qué hizo cada regla de esa persona con un expediente. */
export function FichaAviso({ userId }: { userId: number }) {
  const campo = useId();
  const [texto, setTexto] = useState("");
  const [buscado, setBuscado] = useState("");
  const { data, isFetching, error, refetch } = useAvisoDeExpediente(userId, buscado);

  return (
    <div className="space-y-3">
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          setBuscado(idDeLoPegado(texto));
        }}
      >
        <Field
          label="Expediente"
          htmlFor={campo}
          hint="Pega la dirección de su ficha en Outvey o su identificador completo. El número de expediente suelto no sirve."
        >
          <Input id={campo} value={texto} maxLength={1000} onChange={(e) => setTexto(e.target.value)} />
        </Field>
        <Button type="submit" variant="outline" size="sm" disabled={!texto.trim() || isFetching}>
          Ver qué pasó
        </Button>
      </form>
      {isFetching ? (
        <div role="status" aria-label="Buscando el expediente">
          <Skeleton className="h-16 w-full" />
        </div>
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudo comprobar el expediente"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : data ? (
        <Resultado aviso={data} />
      ) : null}
    </div>
  );
}

function Resultado({ aviso }: { aviso: AvisoDeExpediente }) {
  if (!aviso.existe) {
    return (
      <p role="status" className="text-tf-body">
        No encontramos ese expediente. Pega la dirección de su ficha o su identificador completo.
      </p>
    );
  }
  return (
    <div role="status" className="space-y-2">
      <p className="text-tf-body font-medium">{aviso.titulo ?? aviso.id_externo}</p>
      <p className="text-tf-meta text-muted-foreground">
        {aviso.entro ? `Entró en Outvey el ${formatDateTime(aviso.entro)}.` : "No consta cuándo entró en Outvey."}
        {aviso.duplicado_de && ` Es un duplicado de ${aviso.duplicado_de}.`}
        {aviso.descartado_el && ` Lo descartó esa persona o su equipo el ${formatDate(aviso.descartado_el)}.`}
        {aviso.oportunidades.length > 0 &&
          ` Ya lo tiene como oportunidad: ${aviso.oportunidades.map((e) => statusLabel(e).toLowerCase()).join(", ")}.`}
      </p>
      {aviso.reglas.length === 0 ? (
        <p className="text-tf-body">No tiene ninguna regla que le avise, ni suya ni de su equipo.</p>
      ) : (
        <ul className="divide-divider divide-y">
          {aviso.reglas.map((regla) => (
            <li key={regla.regla_id} className="py-2">
              <p className="text-tf-body font-medium">
                {regla.nombre}
                {regla.del_equipo && <span className="text-muted-foreground font-normal"> (del equipo)</span>}
              </p>
              <p className="text-tf-meta text-muted-foreground max-w-prose">{regla.texto}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
