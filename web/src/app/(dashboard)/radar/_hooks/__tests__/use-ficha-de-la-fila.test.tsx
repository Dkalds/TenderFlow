import { expect, it } from "vitest";
import { act, renderHook, screen, waitFor } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { useFichaFlotante } from "@/components/ficha/enlace-ficha";
import { useFichaDeLaFila } from "../use-ficha-de-la-fila";
import type { RadarConsola } from "../use-radar-consola";

const fila = (nombre: string, activa: boolean) =>
  `<div data-active="${activa}"><button data-slot="radar-fila-seleccion">${nombre}</button></div>`;

const ASISTENTE = '<div role="dialog"><button>Preguntar</button></div>';
const INSPECTOR = '<div role="dialog" data-slot="radar-inspector"></div>';

// En tableta la ficha es una hoja: al cerrarla aún está en pantalla, con el foco dentro.
it.each([
  ["desde la propia hoja, el foco va a la fila activa", "", "Cerrar", "Dos"],
  ["desde otro control, el foco no se mueve", "", "Filtros", "Filtros"],
  ["desde el Asistente, el foco no se mueve", ASISTENTE, "Preguntar", "Preguntar"],
  ["con el inspector delante, el foco no va a la fila que tapa", INSPECTOR, "Cerrar", "Cerrar"],
])("al cerrar la ficha %s", async (_caso, ademas, desde, destino) => {
  document.body.innerHTML = `${fila("Uno", false)}${fila("Dos", true)}<button>Filtros</button>${ademas}<div role="dialog" data-slot="ficha-flotante"><button>Cerrar</button></div>`;
  const consola = { rows: [{ id_externo: "LIC-2" }], activeIndex: 0, setSelected: () => {} } as unknown as RadarConsola;
  const { result } = renderHook(
    () => {
      const [, setVer] = useFichaFlotante();
      return { ver: useFichaDeLaFila(consola).ver, setVer };
    },
    { wrapper: withNuqsTestingAdapter({ searchParams: { ver: "LIC-2" }, hasMemory: true }) },
  );

  screen.getByText(desde).focus();
  await act(() => result.current.setVer(null));
  await waitFor(() => expect(result.current.ver).toBeNull());
  expect(screen.getByText(destino)).toHaveFocus();
});
