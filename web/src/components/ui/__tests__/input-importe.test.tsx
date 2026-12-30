import * as React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InputImporte } from "@/components/ui/input-importe";

const alCambiar = vi.fn();
function Dueno({ inicial }: { inicial: number | null }) {
  const [valor, setValor] = React.useState(inicial);
  const cambiar = (importe: number | null) => {
    setValor(importe);
    alCambiar(importe);
  };
  return (
    <>
      <InputImporte aria-label="Importe" valor={valor} onCambiar={cambiar} />
      <button onClick={() => setValor(1234.5)}>Desde fuera</button>
    </>
  );
}

const campo = () => screen.getByLabelText("Importe");
const escribir = (value: string) => fireEvent.change(campo(), { target: { value } });

describe("InputImporte", () => {
  it("«450.000» son 450.000 euros y lo escrito no se reescribe al teclear", () => {
    render(<Dueno inicial={null} />);
    escribir("450.000");
    expect(alCambiar).toHaveBeenLastCalledWith(450000);
    expect(campo()).toHaveValue("450.000");

    escribir("1.234.567,8");
    expect(alCambiar).toHaveBeenLastCalledWith(1234567.8);

    // A medio decimal: la coma no desaparece bajo el cursor.
    escribir("450,");
    expect(campo()).toHaveValue("450,");
  });

  it("lo que no es un importe se marca y no vale nada; vacío no es un error", () => {
    render(<Dueno inicial={100} />);
    escribir("mucho");
    expect(alCambiar).toHaveBeenLastCalledWith(null);
    expect(campo()).toHaveAttribute("aria-invalid", "true");
    expect(campo()).toHaveValue("mucho");

    escribir("");
    expect(campo()).not.toHaveAttribute("aria-invalid");
  });

  it("si el valor cambia desde fuera, el campo lo enseña", () => {
    render(<Dueno inicial={100} />);
    fireEvent.click(screen.getByRole("button", { name: "Desde fuera" }));
    expect(campo()).toHaveValue("1234,5");
  });
});
