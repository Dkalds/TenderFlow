"use client";

import * as React from "react";
import { Copy, Link2, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useEnlacesCompartidos } from "@/hooks/use-enlaces-compartidos";
import { toast } from "@/lib/toast";
import { formatDate } from "@/lib/utils";

function CompartirComiteContenido({ pursuitId }: { pursuitId: number }) {
  const idAviso = React.useId();
  const [etiqueta, setEtiqueta] = React.useState("");
  const [recienCreado, setRecienCreado] = React.useState<string | null>(null);
  const { lista, crear, revocar } = useEnlacesCompartidos(pursuitId, true);
  // El enlace solo se ve ahora, y «Crear» pierde el foco al desactivarse: va a copiarlo.
  const copiarRef = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => copiarRef.current?.focus(), [recienCreado]);

  const copiar = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      toast.success("Enlace copiado al portapapeles");
    } catch {
      toast.error("No se pudo copiar el enlace");
    }
  };

  const activos = (lista.data?.items ?? []).filter((i) => i.activo);

  return (
    <>
      <div id={idAviso} className="space-y-1">
        <p className="text-tf-meta font-semibold">Enlace temporal de solo lectura</p>
        <p className="text-tf-meta">
          Cualquiera que tenga el enlace verá la oferta prevista, la decisión y su motivo, la etiqueta, y si tu empresa
          cumple la solvencia, las certificaciones y el equipo que se piden. Si esos datos cambian, verá los nuevos.
        </p>
        <p className="text-tf-micro text-muted-foreground">
          Para dirección o socios de UTE sin cuenta. No incluye costes de ejecución, márgenes ni notas internas.
        </p>
      </div>

      <form
        className="flex gap-1.5"
        onSubmit={(e) => {
          e.preventDefault();
          crear.mutate(etiqueta.trim() || null, {
            onSuccess: (creado) => {
              const url = typeof window !== "undefined" ? `${window.location.origin}${creado.path}` : creado.path;
              setRecienCreado(url);
              setEtiqueta("");
            },
          });
        }}
      >
        <Input
          value={etiqueta}
          onChange={(e) => setEtiqueta(e.target.value)}
          placeholder="Etiqueta opcional (ej. Comité jueves)"
          maxLength={120}
          // Al abrirse, el foco cae aquí: sin esto un lector de pantalla se salta el aviso.
          aria-describedby={idAviso}
          className="text-tf-meta h-8"
        />
        <Button type="submit" size="sm" disabled={crear.isPending}>
          {crear.isPending ? "Creando…" : "Crear"}
        </Button>
      </form>

      {recienCreado && (
        <div className="border-divider bg-secondary space-y-1.5 rounded-md border p-2">
          <p className="text-tf-micro font-medium">Cópialo ahora (no se vuelve a mostrar):</p>
          <div className="flex items-center gap-1.5">
            <code className="text-tf-micro min-w-0 flex-1 truncate">{recienCreado}</code>
            <Button
              ref={copiarRef}
              type="button"
              size="xs"
              variant="outline"
              onClick={() => void copiar(recienCreado)}
              aria-label="Copiar enlace compartido"
            >
              <Copy className="h-3 w-3" aria-hidden="true" />
            </Button>
          </div>
        </div>
      )}

      {activos.length > 0 && (
        <ul className="border-divider space-y-1.5 border-t pt-2">
          {activos.map((item) => (
            <li key={item.id} className="text-tf-meta flex items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate font-medium">{item.etiqueta || `Enlace #${item.id}`}</p>
                <p className="text-tf-micro text-muted-foreground">Caduca {formatDate(item.expires_at)}</p>
              </div>
              <Button
                type="button"
                size="xs"
                variant="ghost"
                disabled={revocar.isPending}
                onClick={() => revocar.mutate(item.id)}
                aria-label={`Revocar ${item.etiqueta || `enlace ${item.id}`}`}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function CompartirComite({ pursuitId }: { pursuitId: number }) {
  const [abierto, setAbierto] = React.useState(false);

  return (
    <Popover open={abierto} onOpenChange={setAbierto}>
      <PopoverTrigger asChild>
        <Button type="button" size="sm" variant="outline">
          <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
          Compartir dossier
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-label="Compartir dossier" align="end" className="w-[340px] space-y-3">
        {abierto && <CompartirComiteContenido pursuitId={pursuitId} />}
      </PopoverContent>
    </Popover>
  );
}
