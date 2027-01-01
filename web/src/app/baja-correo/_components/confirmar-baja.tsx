"use client";

import Link from "next/link";
import { Puerta } from "@/app/(publico)/_components/puerta";
import { Aviso } from "@/components/console/aviso";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/query-feedback";
import { useBajaCorreo, type EnlaceDeBaja } from "../_hooks/use-baja-correo";

const TEXTOS = {
  alertas: {
    titulo: "Pausa tus alertas",
    lede: "Se pausan todas tus alertas de licitaciones y dejas de recibir su resumen por correo. No se borra ninguna: puedes reactivarlas cuando quieras.",
    boton: "Pausar mis alertas",
    haciendo: "Pausando…",
    hecho: "Tus alertas están en pausa",
    despues: "No recibirás más resúmenes hasta que reactives alguna en Mi Watchlist.",
    destino: "/mi-watchlist",
    destinoHecho: "/mi-watchlist",
    enlace: "Ir a Mi Watchlist",
  },
  tipo: {
    titulo: "Deja de recibir este correo",
    lede: "Se apaga por correo solo este tipo de aviso. Los demás siguen como estaban.",
    boton: "Dejar de recibirlo",
    haciendo: "Apagando…",
    hecho: "Ya no recibirás ese correo",
    despues: "Puedes volver a activarlo en Mi perfil, con tus otros avisos.",
    destino: "/mi-perfil?vista=avisos",
    destinoHecho: "/mi-perfil?vista=avisos&baja=1",
    enlace: "Ir a mis avisos",
  },
} satisfies Record<EnlaceDeBaja["de"], Record<string, string>>;

/** Pregunta, hace la baja con el botón y dice cómo ha quedado. Sin enlace entero, no hay botón. */
export function ConfirmarBaja({ enlace }: { enlace: EnlaceDeBaja | null }) {
  const baja = useBajaCorreo();

  if (!enlace) {
    return (
      <Puerta
        titulo="Deja de recibir un correo"
        panel={
          <Aviso tone="warning" title="Falta parte del enlace">
            Abre otra vez el enlace desde el correo, sin recortarlo. También puedes elegir qué correos recibes en Mi
            perfil.
          </Aviso>
        }
      >
        <Button asChild variant="outline" className="w-full">
          <Link href={TEXTOS.tipo.destino}>{TEXTOS.tipo.enlace}</Link>
        </Button>
      </Puerta>
    );
  }

  const textos = TEXTOS[enlace.de];
  const sinFirma = baja.error instanceof ApiError && baja.error.status === 403;

  let panel: React.ReactNode;
  if (baja.isSuccess) {
    panel = (
      <Aviso tone="success" title={textos.hecho}>
        {textos.despues}
      </Aviso>
    );
  } else if (sinFirma) {
    panel = (
      <Aviso tone="danger" title="El enlace no es válido">
        No hemos cambiado nada. Usa el enlace del último correo que hayas recibido, o cámbialo desde tu cuenta.
      </Aviso>
    );
  } else {
    panel = (
      <div className="space-y-4">
        {baja.isError && <Aviso tone="danger">{getErrorMessage(baja.error, "accion")}</Aviso>}
        <Button className="w-full" disabled={baja.isPending} onClick={() => baja.mutate(enlace)}>
          {baja.isPending ? textos.haciendo : textos.boton}
        </Button>
      </div>
    );
  }

  return (
    <Puerta titulo={textos.titulo} lede={baja.isSuccess || sinFirma ? undefined : textos.lede} panel={panel}>
      {(baja.isSuccess || sinFirma) && (
        <Button asChild variant="outline" className="w-full">
          <Link href={baja.isSuccess ? textos.destinoHecho : textos.destino}>{textos.enlace}</Link>
        </Button>
      )}
    </Puerta>
  );
}
