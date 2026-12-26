import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { RuleFormFields } from "../_components/rule-form-fields";
import type { RuleFormState } from "../_hooks/watchlist-rule-types";

const FORM: RuleFormState = {
  keyword: "",
  cpv: "",
  min_importe: "",
  ccaa: "",
  frequency: "daily",
  tecnologia: "",
  organo: "",
  procedimiento: "",
  tipo_contrato: "",
  banda_min: "",
  plazo_min_dias: "",
  max_importe: "",
  provincia: "",
  cierre_desde: "",
  cierre_hasta: "",
};

const CATALOGOS = {
  procedimiento: [{ codigo: "6", etiqueta: "Contrato menor", descripcion: "" }],
  tipo_contrato: [
    { codigo: "1", etiqueta: "Suministros", descripcion: "" },
    { codigo: "2", etiqueta: "Servicios", descripcion: "" },
  ],
  provincia: [
    { nombre: "Cádiz", ccaa: "Andalucía" },
    { nombre: "Sevilla", ccaa: "Andalucía" },
    { nombre: "Zaragoza", ccaa: "Aragón" },
  ],
};

function pinta(valores: Partial<RuleFormState>) {
  const onChange = vi.fn();
  render(
    <RuleFormFields
      value={{ ...FORM, ...valores }}
      onChange={onChange}
      ccaaList={["__all__", "Andalucia", "Aragon"]}
      catalogos={CATALOGOS}
      idPrefix="t"
    />,
  );
  return onChange;
}

function abre(nombre: string) {
  fireEvent.keyDown(screen.getByRole("combobox", { name: nombre }), { key: "ArrowDown" });
}

describe("RuleFormFields: listas CODICE", () => {
  it("el tipo de contrato y el procedimiento guardan el código y enseñan la etiqueta", () => {
    pinta({ tipo_contrato: "2", procedimiento: "6" });

    expect(screen.getByRole("combobox", { name: "Tipo de contrato" })).toHaveTextContent("Servicios");
    expect(screen.getByRole("combobox", { name: "Procedimiento" })).toHaveTextContent("Contrato menor");
  });

  it("un valor que el catálogo no trae se enseña tal cual, no como «Cualquiera»", () => {
    // Una regla guardada con la palabra del selector antiguo.
    pinta({ tipo_contrato: "servicios" });

    expect(screen.getByRole("combobox", { name: "Tipo de contrato" })).toHaveTextContent("servicios");
  });
});

describe("RuleFormFields: provincia y comunidad", () => {
  it("con comunidad elegida solo ofrece sus provincias", () => {
    // La comunidad viaja sin tilde y el catálogo la trae con ella.
    pinta({ ccaa: "Andalucia" });
    abre("Provincia");

    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["Todas", "Cádiz", "Sevilla"]);
  });

  it("cambiar de comunidad quita la provincia que no es suya, y solo esa", () => {
    const onChange = pinta({ ccaa: "Andalucia", provincia: "Sevilla" });
    abre("Comunidad autónoma");
    fireEvent.click(screen.getByRole("option", { name: "Aragón" }));
    expect(onChange).toHaveBeenLastCalledWith({ ccaa: "Aragon", provincia: "" });
  });

  it("quitar la comunidad deja la provincia", () => {
    const onChange = pinta({ ccaa: "Andalucia", provincia: "Sevilla" });
    abre("Comunidad autónoma");
    fireEvent.click(screen.getByRole("option", { name: "Todas" }));
    expect(onChange).toHaveBeenLastCalledWith({ ccaa: "" });
  });
});
