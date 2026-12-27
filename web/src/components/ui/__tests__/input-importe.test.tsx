import * as React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InputImporte } from "@/components/ui/input-importe";

afterEach(cleanup);

function Dueno({ inicial, alCambiar }: { inicial: number | null; alCambiar: (importe: number | null) => void }) {
  const [valor, setValor] = React.useState(inicial);
  return (
    <>
      <InputImporte
        aria-label="Importe"
        valor={valor}
        onCambiar={(importe) => {
          setValor(importe);
          alCambiar(importe);
        }}
      />
      <button onClick={() => setValor(1234.5)}>Desde fuera</button>
    </>
  );
}

const escribir = (value: string) => fireEvent.change(screen.getByLabelText("Importe"), { target: { value } });

describe("InputImporte", () => {
  it("«450.000» son 450.000 euros y lo escrito no se reescribe al teclear", () => {
    const alCambiar = vi.fn();
    render(<Dueno inicial={null} alCambiar={alCambiar} />);

    escribir("450.000");
    expect(alCambiar).toHaveBeenLastCalledWith(450000);
    expect(screen.getByLabelText("Importe")).toHaveValue("450.000");

    escribir("1.234.567,8");
    expect(alCambiar).toHaveBeenLastCalledWith(1234567.8);

    // A medio decimal: la coma no desaparece bajo el cursor.
    escribir("450,");
    expect(screen.getByLabelText("Importe")).toHaveValue("450,");
  });

  it("lo que no es un importe se marca y no vale nada; vacío no es un error", () => {
    const alCambiar = vi.fn();
    render(<Dueno inicial={100} alCambiar={alCambiar} />);

    escribir("mucho");
    expect(alCambiar).toHaveBeenLastCalledWith(null);
    expect(screen.getByLabelText("Importe")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Importe")).toHaveValue("mucho");

    escribir("");
    expect(screen.getByLabelText("Importe")).not.toHaveAttribute("aria-invalid");
  });

  it("si el valor cambia desde fuera, el campo lo enseña", () => {
    render(<Dueno inicial={100} alCambiar={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Desde fuera" }));
    expect(screen.getByLabelText("Importe")).toHaveValue("1234,5");
  });
});
