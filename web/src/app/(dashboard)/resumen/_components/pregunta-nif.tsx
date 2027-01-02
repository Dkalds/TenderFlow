"use client";

import { type FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { descartarNif } from "@/components/onboarding/descarte";
import { dejarNif, NIF_NO_CUADRA, nifLimpio } from "@/components/onboarding/nif-de-entrada";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";

/** Lo primero que ve una cuenta vacía: con el NIF, Equipo › Empresa monta casi todo lo demás. */
export function PreguntaNif({ onDescartar }: { onDescartar: () => void }) {
  const router = useRouter();
  const [texto, setTexto] = useState("");
  const [error, setError] = useState<string | null>(null);

  const buscar = (evento: FormEvent) => {
    evento.preventDefault();
    const nif = nifLimpio(texto);
    setError(nif ? null : texto.trim() ? NIF_NO_CUADRA : "Escribe el NIF de tu empresa.");
    if (!nif) return;
    dejarNif(nif);
    router.push("/equipo?tab=organizacion");
  };

  return (
    <>
      <h1 className="font-display text-tf-portada">
        <span className="sr-only">Resumen. </span>
        ¿Cuál es el NIF <span className="text-orilla block">de tu empresa?</span>
      </h1>
      {/* En una pantalla estrecha la orilla pasa por detrás: con su fondo se sigue leyendo. */}
      <form
        onSubmit={buscar}
        noValidate
        className="border-rail-line bg-rail mt-3 w-full max-w-90 space-y-3 rounded-xl @max-4xl:border @max-4xl:p-4 @4xl:mt-5"
      >
        <p className="text-tf-lede font-normal text-pretty">Con eso montamos casi todo.</p>
        <Field label="NIF" htmlFor="resumen-nif" error={error}>
          <Input
            id="resumen-nif"
            value={texto}
            onChange={(evento) => {
              setTexto(evento.target.value);
              setError(null);
            }}
            placeholder="B00000000"
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            maxLength={20}
            className="bg-rail font-display text-tf-title h-12 px-4 uppercase"
          />
        </Field>
        <div className="flex items-center gap-x-3">
          <Button type="submit" size="lg" className="text-tf-lede h-12 px-5 font-semibold">
            Buscar
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="text-tf-body h-12 px-3 underline underline-offset-4"
            onClick={() => {
              descartarNif();
              onDescartar();
            }}
          >
            Ahora no
          </Button>
        </div>
      </form>
    </>
  );
}
