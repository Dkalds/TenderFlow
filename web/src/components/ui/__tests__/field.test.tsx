import type { ComponentProps } from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Field, ariaDeField, idAyuda, ETIQUETA_CAMPO } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { idError } from "@/lib/forms/campo";

function control(props: Partial<ComponentProps<typeof Field>> = {}, descripcion?: string) {
  render(
    <Field label="CPV" htmlFor="cpv" {...props}>
      <Input id="cpv" aria-describedby={descripcion} />
    </Field>,
  );
  return screen.getByLabelText("CPV");
}

/** El contrato de los formularios para el lector de pantalla está en `lib/forms/campo.tsx`. */
describe("Field", () => {
  it("la etiqueta nombra el control a 12 px, y sin pista ni error no le añade nada", () => {
    const campo = control();
    expect(campo).toHaveAttribute("id", "cpv");
    expect(campo).not.toHaveAttribute("aria-describedby");
    expect(campo).not.toHaveAttribute("aria-invalid");
    const etiqueta = screen.getByText("CPV");
    expect(etiqueta.className).toBe(ETIQUETA_CAMPO);
    expect(etiqueta).toHaveClass("text-tf-meta");
    expect(etiqueta.className).not.toMatch(/text-sm/);
  });

  it("la pista describe el control", () => {
    const campo = control({ hint: "Ocho cifras, sin guion." });
    expect(campo).toHaveAttribute("aria-describedby", idAyuda("cpv"));
    expect(campo).toHaveAccessibleDescription("Ocho cifras, sin guion.");
  });

  it("con error, el control se marca inválido y el error va antes que la pista", () => {
    const campo = control({ hint: "Ocho cifras.", error: "El CPV tiene ocho cifras." });
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAttribute("aria-describedby", `${idError("cpv")} ${idAyuda("cpv")}`);
    expect(screen.getByText("El CPV tiene ocho cifras.")).toHaveAttribute("id", idError("cpv"));
    // Sin región viva por campo: el error se lee al llegar al campo.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("conserva las descripciones que ya traía el control", () => {
    expect(control({ hint: "Opcional." }, "general")).toHaveAttribute("aria-describedby", `${idAyuda("cpv")} general`);
  });
});

it("ariaDeField da los atributos para un control anidado (el trigger de un Select)", () => {
  expect(ariaDeField("region", { hint: true, error: "Elige una." })).toEqual({
    "aria-invalid": true,
    "aria-describedby": `${idError("region")} ${idAyuda("region")}`,
  });
  expect(ariaDeField("region", {})).toEqual({ "aria-invalid": undefined, "aria-describedby": undefined });
});
