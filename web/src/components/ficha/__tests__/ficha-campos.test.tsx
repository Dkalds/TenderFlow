import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { FichaCalendario, FichaCampos } from "../ficha-campos";

const enDias = (dias: number) => new Date(Date.now() + dias * 86_400_000).toISOString();

describe("FichaCalendario", () => {
  it("tiñe la fecha límite, texto y punto, solo en la última semana", () => {
    const { container, rerender } = render(
      <FichaCalendario licitacion={{ fecha_publicacion: enDias(-10), fecha_limite: enDias(12) }} />,
    );
    expect(screen.getByText("12 d para cierre")).toHaveClass("text-muted-foreground");
    expect(container.innerHTML).not.toContain("--urgency-");

    rerender(<FichaCalendario licitacion={{ fecha_publicacion: enDias(-10), fecha_limite: enDias(6) }} />);
    expect(screen.getByText("6 d para cierre")).toHaveClass("text-[hsl(var(--urgency-high))]");
    expect(container.innerHTML).toContain("bg-[hsl(var(--urgency-high))]");
  });
});

describe("FichaCampos", () => {
  const campo = (rotulo: string) => screen.getByText(rotulo).nextElementSibling;
  const pintar = (datos: Partial<LicitacionDetail>) =>
    render(<FichaCampos licitacion={{ id_externo: "L", ...datos } as LicitacionDetail} variante="completa" />, {
      wrapper: conProveedores(crearQueryClientDePrueba()),
    });

  it.each([
    [null, "No consta"],
    [{ europeos: false, programas: [] }, "No"],
    [{ europeos: true, programas: [] }, "Sí"],
    [{ europeos: true, programas: ["FEDER (desarrollo regional)"] }, "FEDER (desarrollo regional)"],
    [{ europeos: true, programas: ["FEMP (mar y pesca)"], descripcion: "ESFEMP2021" }, "FEMP (mar y pesca)ESFEMP2021"],
    // Un programa nacional no dice si además los hay europeos.
    [{ europeos: null, programas: ["Programa nacional"] }, "No constaPrograma nacional"],
  ])("los fondos europeos %j se leen «%s»", (fondos, dicho) => {
    pintar({ fondos });
    expect(campo("Fondos europeos")).toHaveTextContent(new RegExp(`^${dicho.replace(/[()]/g, "\\$&")}$`));
  });

  it("el contacto se escribe y se llama desde la ficha", () => {
    pintar({ contacto: { email: "contratacion@ayto.example", telefono: "+34 912 345 678" } });
    expect(screen.getByRole("link", { name: "contratacion@ayto.example" })).toHaveAttribute(
      "href",
      "mailto:contratacion@ayto.example",
    );
    expect(screen.getByRole("link", { name: "+34 912 345 678" })).toHaveAttribute("href", "tel:+34912345678");
  });

  it("un teléfono que no se puede marcar se lee, sin enlace; y sin contacto, no consta", () => {
    const { unmount } = pintar({ contacto: { telefono: "Ext. 1203" } });
    expect(campo("Contacto del órgano")).toHaveTextContent("Ext. 1203");
    expect(screen.queryByRole("link")).toBeNull();
    unmount();
    pintar({ contacto: null });
    expect(campo("Contacto del órgano")).toHaveTextContent("No consta");
  });

  it("dice a cuántos días paga la administración, y sin dato no dice nada", () => {
    const pago = (dias: number) => ({
      administracion: "Ayuntamiento de Getafe",
      dias,
      periodo: "2026-10",
      fuente_url: "https://www.hacienda.gob.es/cdi/pmp/publicacion-pmp-2026-10.xlsx",
    });
    const sinDato = pintar({});
    expect(screen.queryByText("Pago a proveedores")).toBeNull();
    sinDato.unmount();

    // Redondeado a 30 escondería que pasa del máximo legal, que va al lado.
    const conDato = pintar({ pago: pago(30.44) });
    expect(screen.getByText("30,4 días de media")).toBeInTheDocument();
    expect(campo("Pago a proveedores")).toHaveTextContent("desde que aprueba lo entregado, no desde la factura");
    conDato.unmount();

    // 0,35 días es una cifra de verdad: redondeada sería un cero.
    pintar({ pago: pago(0.35) });
    expect(screen.getByText("Menos de un día de media")).toBeInTheDocument();
  });
});
