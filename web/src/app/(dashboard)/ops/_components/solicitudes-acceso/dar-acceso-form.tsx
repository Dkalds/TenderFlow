"use client";

/**
 * Dar acceso a alguien que no lo ha pedido: quien llega por conversación o por
 * un comercial. Hasta ahora había que rellenar el formulario público por él.
 */

import { useState } from "react";
import { SectionTitle, Segmented } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { correo } from "@/lib/forms/valores";
import { type ConcesionBody, useDarAcceso } from "../../_hooks/use-solicitudes-acceso";
import { ConfirmarEnFila } from "./confirmar-en-fila";

const CAMPO = "dar-acceso-valor";
const TIPOS = [
  { value: "email", label: "Correo" },
  { value: "domain", label: "Dominio" },
] as const;

/** Lo mismo que rechaza la API (`normalize_grant`), dicho junto al campo. */
function errorDe({ kind, value }: ConcesionBody): string | undefined {
  if (kind === "email") return correo.safeParse(value).error?.issues[0]?.message;
  return /^@?[^\s@/:,]+\.[^\s@/:,]+$/.test(value) ? undefined : "Escribe un dominio, como empresa.com.";
}

export function DarAccesoForm() {
  const darAcceso = useDarAcceso();
  const [kind, setKind] = useState<ConcesionBody["kind"]>("email");
  const [value, setValue] = useState("");
  const [error, setError] = useState<string>();
  const [porConfirmar, setPorConfirmar] = useState<ConcesionBody | null>(null);

  // Lo que se confirma es lo que se leyó: tocar el campo obliga a volver a pedirlo.
  const cambiar = () => {
    setError(undefined);
    setPorConfirmar(null);
  };

  return (
    <form
      noValidate
      className="border-divider mt-5 border-t pt-4"
      onSubmit={(e) => {
        e.preventDefault();
        const concesion = { kind, value: value.trim() };
        const fallo = errorDe(concesion);
        setError(fallo);
        setPorConfirmar(fallo ? null : concesion);
      }}
    >
      <SectionTitle as="h3">Dar acceso sin solicitud</SectionTitle>
      <Segmented
        aria-label="A quién se da acceso"
        value={kind}
        options={TIPOS}
        onChange={(nuevo) => {
          setKind(nuevo);
          cambiar();
        }}
        className="mb-2"
      />
      <div className="flex flex-wrap items-end gap-2">
        <Field
          label={kind === "email" ? "Correo de la persona" : "Dominio de la empresa"}
          htmlFor={CAMPO}
          error={error}
          className="min-w-56 flex-1"
        >
          <Input
            id={CAMPO}
            type={kind === "email" ? "email" : "text"}
            autoComplete="off"
            maxLength={254}
            placeholder={kind === "email" ? "persona@empresa.com" : "empresa.com"}
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              cambiar();
            }}
          />
        </Field>
        {!porConfirmar && (
          <Button type="submit" disabled={!value.trim()}>
            Dar acceso
          </Button>
        )}
      </div>
      {porConfirmar && (
        <div className="mt-2">
          <ConfirmarEnFila
            aviso={
              porConfirmar.kind === "email"
                ? `${porConfirmar.value} podrá entrar y recibirá un correo que se lo dice.`
                : `Cualquier cuenta @${porConfirmar.value.replace(/^@/, "")} podrá entrar. No se avisa a nadie por correo.`
            }
            boton="dar acceso"
            ocupado={darAcceso.isPending}
            onCancelar={() => setPorConfirmar(null)}
            onConfirmar={() =>
              darAcceso.mutate(porConfirmar, {
                onSuccess: () => setValue(""),
                onSettled: () => setPorConfirmar(null),
              })
            }
          />
        </div>
      )}
    </form>
  );
}
