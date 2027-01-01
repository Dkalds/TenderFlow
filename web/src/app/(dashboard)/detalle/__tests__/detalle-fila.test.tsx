/**
 * Una fila de la tabla de Detalle: ocho columnas, con órgano, CCAA,
 * procedimiento, expediente, CPV y publicación dentro de «Licitación», la fecha
 * límite en la suya, y filtros cruzados que filtran sin abrir la ficha.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { formatDate } from "@/lib/utils";
import { conProveedores } from "@/test/proveedores";
import type { MergedRow } from "../_hooks/detalle-table-model";

vi.mock("@/hooks/use-meta-filters", () => ({
  useMetaFilters: () => ({
    data: {
      procedimiento: [
        {
          codigo: "1",
          etiqueta: "Abierto",
          descripcion: "Cualquier empresa puede presentar oferta.",
        },
      ],
    },
  }),
}));
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => <button type="button">Añadir a favoritos</button> }));

import { COLUMNS, columnasDe } from "../_components/detalle-columnas";
import { DetalleFila } from "../_components/detalle-fila";

const FILA = {
  id_externo: "placsp:41261680169928:CSE/9900/1101235435/26/PA",
  expediente: "CSE/9900/1101235435/26/PA",
  titulo: "Servicios de mantenimiento y soporte del Sistema de virtualización del puesto de trabajo",
  organo_contratacion: "Servicio Murciano de Salud - Gerencia",
  importe: 942_990,
  estado: "PUB",
  fecha_publicacion: "2026-10-27",
  // Relativa al reloj: `plazoVisual` cuenta los días desde ahora.
  fecha_limite: new Date(Date.now() + 24 * 86_400_000).toISOString(),
  ccaa: "Murcia",
  cpv: "72590000",
  tecnologia: "CLOUD_INFRA",
  procedimiento: "1",
  score: 71.6,
  band: "Atractiva",
} as unknown as MergedRow;

function pintar(cambios: Partial<MergedRow> = {}, vista: { compact?: boolean; conFicha?: boolean } = {}) {
  const handlers = { onOpen: vi.fn(), onToggleCcaa: vi.fn(), onToggleTecnologia: vi.fn() };
  render(
    <table>
      <tbody>
        <DetalleFila
          row={{ ...FILA, ...cambios }}
          index={0}
          open={false}
          picked={false}
          isCursor={false}
          ccaaOn={false}
          tecOn={false}
          compact={false}
          atenuada={false}
          onToggleSelect={vi.fn()}
          {...handlers}
          {...vista}
        />
      </tbody>
    </table>,
    { wrapper: conProveedores() },
  );
  const fila = screen.getByRole("row");
  return { fila, en: within(fila), ...handlers };
}

describe("DetalleFila", () => {
  it("tiene una celda por columna, con los datos sin columna propia dentro de «Licitación»", () => {
    const { en } = pintar();
    expect(en.getAllByRole("cell")).toHaveLength(COLUMNS.length);
    for (const texto of [
      FILA.titulo!,
      "Servicio Murciano de Salud - Gerencia",
      "CSE/9900/1101235435/26/PA",
      "CPV 72590000",
      `pub. ${formatDate("2026-10-27")}`,
      // El procedimiento, con su etiqueta legible del catálogo de `/meta/filters`.
      "Abierto",
    ]) {
      expect(en.getByText(texto)).toBeInTheDocument();
    }
    expect(en.getByRole("button", { name: "Filtrar por Murcia" })).toBeInTheDocument();
  });

  // En móvil la cabecera no se pinta: sin el rótulo, el lector leía «942.990 €»
  // sin decir que es el importe. En escritorio, `md:hidden` lo saca del árbol de
  // accesibilidad para no repetir lo que ya anuncia la cabecera.
  it("nombra cada dato de la tarjeta para el lector del móvil, y solo en móvil", () => {
    const { en } = pintar();
    const celdas = en.getAllByRole("cell");
    COLUMNS.slice(3).forEach((columna, i) => {
      const celda = celdas[3 + i];
      // `^Importe:` y no `^Importe: `: jsdom junta los dos textos sin el espacio que sí pone Chromium.
      expect(celda, columna.key).toHaveAccessibleName(new RegExp(`^${columna.label}:`));
      if (columna.key === "estado") {
        // La chapa ya se nombra «Estado: Publicada»: un rótulo lo diría dos veces.
        expect(within(celda).queryByText("Estado:")).toBeNull();
        return;
      }
      expect(within(celda).getByText(`${columna.label}:`)).toHaveClass("sr-only", "md:hidden");
    });
    // El título ya es el nombre de la fila: rotularlo sería ruido en cada tarjeta.
    expect(within(celdas[2]).queryByText("Licitación:")).toBeNull();
  });

  it("sin estado, la raya de la celda también dice su columna", () => {
    const celda = pintar({ estado: null }).en.getAllByRole("cell")[6];
    expect(celda).toHaveAccessibleName(/^Estado:/);
    expect(within(celda).getByText("Estado:")).toHaveClass("sr-only", "md:hidden");
  });

  it("da a la fecha límite columna propia, y pinta el score en su cota sin repetir la banda a la vista", () => {
    const celdas = pintar().en.getAllByRole("cell");
    // Con la hora a la que cierra: es la que manda el último día.
    expect(celdas[5]).toHaveTextContent(/24 d, a las \d\d:\d\d$/);
    // Sin color más allá de la última semana: así destaca lo que aprieta.
    expect(celdas[5].innerHTML).not.toContain("--urgency-");
    const score = celdas[COLUMNS.length - 1];
    expect(score.querySelector("[data-slot=cota-score]")).toHaveTextContent(/^72$/);
    expect(within(score).getByText("Atractiva")).toHaveClass("sr-only");
  });

  it("en compacta queda en una línea: expediente, CPV y publicación solo en la tarjeta del móvil", () => {
    const { fila, en } = pintar({}, { compact: true });
    expect(fila).toHaveClass("h-9");
    const codigos = en.getByText(/^pub\./).parentElement;
    expect(codigos).toHaveTextContent(/CPV/);
    expect(codigos).toHaveClass("md:hidden");
    expect(codigos).not.toHaveClass("max-md:hidden");
    expect(en.getByRole("button", { name: "Filtrar por Murcia" })).toBeInTheDocument();
  });

  it("con la ficha al lado deja tres celdas de dato, con el plazo bajo el importe", () => {
    const { en } = pintar({}, { conFicha: true });
    const celdas = en.getAllByRole("cell");
    expect(celdas).toHaveLength(columnasDe(true).length);
    expect(celdas[3]).toHaveTextContent(/942\.990\s€24 d, a las \d\d:\d\d$/);
    expect(en.queryByText("Publicada")).toBeNull();
  });

  it("pinta el día de Madrid, no el del servidor: si difieren, la página no hidrata", () => {
    const { en } = pintar({ fecha_limite: "2027-01-09T23:00:00+00:00" });
    expect(en.getByText("10 ene 2027")).toBeInTheDocument();
  });

  it("los filtros cruzados filtran sin abrir la ficha", () => {
    const { fila, en, onOpen, onToggleCcaa, onToggleTecnologia } = pintar();
    fireEvent.click(en.getByRole("button", { name: "Filtrar por Murcia" }));
    fireEvent.click(en.getByRole("button", { name: "Filtrar por Infraestructura, cloud y redes" }));
    expect(onToggleCcaa).toHaveBeenCalledWith("Murcia");
    // Se lee el nombre, pero lo que filtra sigue siendo el código.
    expect(onToggleTecnologia).toHaveBeenCalledWith("CLOUD_INFRA");
    expect(onOpen).not.toHaveBeenCalled();

    fireEvent.click(fila);
    expect(onOpen).toHaveBeenCalledWith(0, FILA.id_externo);
  });

  it("sin término del diccionario enseña la tecnología estimada, sin filtro cruzado", () => {
    const { en } = pintar({ tecnologia: null, ml_tech_principal: "REDES" });
    expect(en.getByText("REDES")).toHaveTextContent("REDES (estimada)");
    expect(en.queryByRole("button", { name: "Filtrar por REDES" })).toBeNull();
  });

  it("sin ninguna etiqueta deja la celda en raya", () => {
    expect(pintar({ tecnologia: null, ml_tech_principal: null }).en.getByText("—")).toBeInTheDocument();
  });
});
