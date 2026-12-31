/** Ops › Ejecuciones: en qué paso se queda cada pliego en plazo y pedir que se lea uno. */
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { fireEvent, screen, within } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { respuesta } from "@/test/respuesta-api";
import { PliegosCard } from "../_components/ejecuciones/pliegos-card";
import { escrituras, fallo, montarOps } from "./montar-ops";

const RESUMEN: Schemas["PliegosResumen"] = {
  embudo: { en_plazo: 750, con_documentos: 731, con_texto: 620, con_ficha: 300, ficha_fallida: 45 },
  motivos: [
    { origen: "proveedor", motivo: "El proveedor de IA contestó en blanco", n: 44 },
    { origen: "documento", motivo: "El anuncio no enlaza ningún pliego", n: 1 },
  ],
  dias: [
    { dia: "2026-12-31", modelo: "modelo-a", hechas: 20, fallidas: 5 },
    { dia: "2026-12-30", modelo: null, hechas: 0, fallidas: 0 },
  ],
  sin_ficha_total: 337,
  sin_ficha: [
    {
      id_externo: "placsp:1:EXP/1",
      titulo: "Soporte SAP",
      fecha_limite: "2027-01-02T12:00:00+00:00",
      motivo: "El proveedor de IA contestó en blanco",
      se_puede_pedir: true,
      intentos: 2,
    },
    {
      id_externo: "ted:2",
      titulo: "Licencias",
      fecha_limite: "2027-01-03",
      motivo: null,
      se_puede_pedir: true,
      intentos: 0,
    },
  ],
  generado_at: "2026-12-31T08:00:00+00:00",
};

const montar = (resumen: unknown = RESUMEN, alLeer: () => unknown = () => ({ licitacion_id: "x", running: true })) =>
  montarOps(<PliegosCard />, (_url, metodo) => (metodo === "GET" ? resumen : alLeer()));

const filaDe = async (texto: string) => within((await screen.findByRole("link", { name: texto })).closest("li")!);

describe("Pliegos de lo que está en plazo", () => {
  it("dice qué parte llega a cada paso y de quién es la culpa de los fallos", async () => {
    montar();

    expect(await screen.findByText("40% de lo que está en plazo")).toBeInTheDocument();
    const deLaIa = within(screen.getByRole("list", { name: "Por el proveedor de IA" }));
    expect(deLaIa.getByText("El proveedor de IA contestó en blanco")).toBeInTheDocument();
    expect(deLaIa.getByText("44")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Por los documentos" })).toBeInTheDocument();
    expect(screen.queryByText("Por otra causa")).not.toBeInTheDocument();
  });

  it("un día sin fichas se dice con palabras y no con dos ceros", async () => {
    montar();

    const fila = within((await screen.findByText("30 dic 2026")).closest("tr")!);
    expect(fila.getByText("Ninguna ficha es de este día")).toBeInTheDocument();
    expect(fila.queryByText("0")).not.toBeInTheDocument();
    expect(screen.getByText(/solo se guarda su última lectura/)).toBeInTheDocument();
  });

  it("lee un pliego solo al confirmar, y la fila queda en cola", async () => {
    const fetchMock = montar();
    const fila = await filaDe("Soporte SAP");
    expect(screen.getByText(/Se enseñan 2 de 337/)).toBeInTheDocument();

    fireEvent.click(fila.getByRole("button", { name: "Volver a leer: Soporte SAP" }));
    expect(escrituras(fetchMock)).toEqual([]);

    fireEvent.click(fila.getByRole("button", { name: /^Confirmar/ }));
    expect(await fila.findByText("En cola")).toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/licitaciones/placsp%3A1%3AEXP%2F1/ficha-pliego/extract-async", undefined],
    ]);
    // El que nunca se intentó no se «vuelve» a leer.
    expect((await filaDe("Licencias")).getByRole("button", { name: "Leer ahora: Licencias" })).toBeEnabled();
  });

  it("al salir de la pestaña y volver, lo pedido sigue en cola y no se ofrece otra vez", async () => {
    function ConPestanas() {
      const [dentro, setDentro] = useState(true);
      return (
        <>
          <button onClick={() => setDentro(!dentro)}>Cambiar de pestaña</button>
          {dentro && <PliegosCard />}
        </>
      );
    }
    montarOps(<ConPestanas />, (_url, metodo) =>
      metodo === "GET" ? RESUMEN : { licitacion_id: "placsp:1:EXP/1", running: true },
    );
    let fila = await filaDe("Soporte SAP");
    fireEvent.click(fila.getByRole("button", { name: "Volver a leer: Soporte SAP" }));
    fireEvent.click(fila.getByRole("button", { name: /^Confirmar/ }));
    await fila.findByText("En cola");

    fireEvent.click(screen.getByRole("button", { name: "Cambiar de pestaña" }));
    expect(screen.queryByText("Soporte SAP")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cambiar de pestaña" }));

    fila = await filaDe("Soporte SAP");
    expect(fila.getByText("En cola")).toBeInTheDocument();
    expect(fila.queryByRole("button")).not.toBeInTheDocument();
  });

  it("si pedirlo no serviría, dice por qué y no pone el botón", async () => {
    montar({
      ...RESUMEN,
      sin_ficha: [
        {
          ...RESUMEN.sin_ficha[0],
          motivo: "El pliego está escaneado y no se le pudo sacar el texto",
          se_puede_pedir: false,
        },
      ],
    });

    const fila = await filaDe("Soporte SAP");
    expect(fila.getByText(/está escaneado/)).toBeInTheDocument();
    expect(fila.queryByRole("button")).not.toBeInTheDocument();
  });

  it("dice cuáles esperan a que alguien los pida y cuáles se releen solos", async () => {
    montar();

    expect(await screen.findByText(/tres veces por algo que no es del proveedor de IA/)).toBeInTheDocument();
  });

  it("si la petición se rechaza, la fila no dice que está en cola", async () => {
    montar(RESUMEN, () => respuesta(429, { detail: "Has gastado tu cupo de IA de hoy." }));
    const fila = await filaDe("Soporte SAP");

    fireEvent.click(fila.getByRole("button", { name: "Volver a leer: Soporte SAP" }));
    fireEvent.click(fila.getByRole("button", { name: /^Confirmar/ }));

    expect(await fila.findByRole("button", { name: "Volver a leer: Soporte SAP" })).toBeEnabled();
    expect(fila.queryByText("En cola")).not.toBeInTheDocument();
  });

  it("sin nada en plazo no saca porcentajes", async () => {
    montar({
      ...RESUMEN,
      embudo: { en_plazo: 0, con_documentos: 0, con_texto: 0, con_ficha: 0, ficha_fallida: 0 },
      motivos: [],
      sin_ficha: [],
      sin_ficha_total: 0,
    });
    expect(await screen.findByText("Nada admite ofertas ahora mismo")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
  });

  it("con la consulta caída lo dice y deja reintentar", async () => {
    montar(fallo());

    // Un 500 se reintenta solo antes de darse por fallido.
    expect(await screen.findByText("No se pudieron cargar los pliegos", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    expect(screen.queryByText("En plazo")).not.toBeInTheDocument();
  });
});
