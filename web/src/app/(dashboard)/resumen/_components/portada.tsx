"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useScopedHref } from "@/lib/filters";
import { PORTADA } from "../_lib/marco";
import type { Accion, Titular } from "../_lib/titular";

const FALLO: Titular = {
  lineas: ["No se pudo", "cargar."],
  texto: "Los cierres no responden. Lo demás sigue en su pantalla.",
  boton: { texto: "Reintentar", accion: "reintentar" },
  seleccion: null,
};
const BOTON = "text-tf-lede h-12 px-5 font-semibold";

function Esqueleto() {
  return (
    <>
      <Skeleton className="mt-3 h-10 w-72 @4xl:mt-5" />
      <Skeleton className="mt-4 h-12 w-48 @4xl:mt-5.5" />
    </>
  );
}

function QueHacer({ texto, boton, onAccion }: Titular & { onAccion: (accion: Accion) => void }) {
  const scopedHref = useScopedHref();
  return (
    <>
      <p data-ocupa="" className="text-tf-lede mt-3 max-w-75 font-normal text-pretty @4xl:mt-5">
        {texto}
      </p>
      <div data-ocupa="" className="mt-4 @4xl:mt-5.5">
        {"href" in boton ? (
          <Button asChild size="lg" className={BOTON}>
            <Link href={scopedHref(boton.href)}>
              {boton.texto}
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        ) : (
          <Button size="lg" className={BOTON} onClick={() => onAccion(boton.accion)}>
            {boton.texto}
          </Button>
        )}
      </div>
    </>
  );
}

/** Lo primero que se lee: cómo está el día y qué hacer. Con `titular` en `null`, se está cargando. */
export function Portada({
  titular,
  fallo,
  onAccion,
}: {
  titular: Titular | null;
  fallo: boolean;
  onAccion: (accion: Accion) => void;
}) {
  const dice = fallo ? FALLO : titular;
  return (
    <div role={fallo ? "alert" : undefined} className={PORTADA}>
      <h1 data-ocupa="" className="font-display text-tf-portada">
        <span className="sr-only">Resumen. </span>
        {dice ? (
          <>
            {dice.lineas[0]}{" "}
            <span className={dice.hoyEsTuyo ? "text-sol block" : "text-orilla block"}>{dice.lineas[1]}</span>
          </>
        ) : (
          <span aria-hidden="true" className="tf-shimmer block h-[2.06em] w-[6.5em] rounded-md" />
        )}
      </h1>
      {dice ? <QueHacer {...dice} onAccion={onAccion} /> : <Esqueleto />}
    </div>
  );
}
