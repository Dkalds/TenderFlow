/** CU-65 — la ficha dice que parece la segunda convocatoria de otra, y qué cambia. */
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { FichaRelanzamiento } from "@/components/ficha/ficha-relanzamiento";
import type { ConvocatoriaAnterior } from "@/lib/api-types";

const ANTERIOR: ConvocatoriaAnterior = {
  id_externo: "EXP/1",
  titulo: "Mantenimiento de la red de centros deportivos",
  motivo: "desierto",
  fecha_publicacion: "2026-09-03",
  importe: 100_000,
  importe_tipo: "sin_iva",
  importe_actual: 120_000,
  dias_de_plazo: 15,
  dias_de_plazo_actual: 20,
};
const nota = (cambios: Partial<ConvocatoriaAnterior> = {}) => {
  render(<FichaRelanzamiento anterior={{ ...ANTERIOR, ...cambios }} />);
  return (screen.getByRole("note").textContent ?? "").replace(/\s/g, " ");
};

describe("FichaRelanzamiento", () => {
  it("dice cómo acabó la anterior, cuándo salió, qué cambia y que es una deducción", () => {
    const texto = nota();
    expect(texto).toContain("Parece la segunda convocatoria de un concurso que quedó desierto");
    expect(texto).toContain("La anterior se publicó el 3 sept 2026.");
    expect(texto).toContain("Presupuesto: 100.000 € sin IVA la anterior, 120.000 € esta.");
    expect(texto).toContain("Plazo para presentarse: 15 días la anterior, 20 días esta.");
    // El título puede decir «segunda convocatoria»: lo que no dice es de cuál.
    expect(texto).toContain("Lo deducimos por el órgano, el título y el presupuesto: el anuncio no dice cuál era.");
    expect(screen.getByRole("link", { name: "Ver la anterior" })).toHaveAttribute("href", "/detalle?lic=EXP%2F1");
  });

  it("lo que no cambia se dice como igual", () => {
    const texto = nota({ motivo: "anulada", importe_actual: 100_000, dias_de_plazo_actual: 15 });
    expect(texto).toContain("de un concurso que se anuló");
    expect(texto).toContain("Presupuesto: el mismo, 100.000 € sin IVA.");
    expect(texto).toContain("Plazo para presentarse: los mismos 15 días.");
  });

  it("lo que no se sabe no se compara ni se inventa", () => {
    const texto = nota({ fecha_publicacion: null, importe_actual: null, dias_de_plazo: null });
    expect(texto).toContain("Presupuesto: 100.000 € sin IVA la anterior.");
    expect(texto).not.toMatch(/Plazo|publicó/);
  });

  it("sin convocatoria anterior no pinta nada", () => {
    const { container } = render(<FichaRelanzamiento anterior={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
