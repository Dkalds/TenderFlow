/**
 * Eliminar una regla pide confirmación en la tarjeta: borrar no se deshace, y
 * la alerta por defecto no vuelve a crearse. Si es la única activa, avisa de
 * que con ella se va el resumen diario y ofrece desactivarla en su lugar.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { organizationKeys } from "@/lib/claves-raiz";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ReglaCard } from "@/app/(dashboard)/mi-watchlist/_components/regla-card";
import { ReglasLista } from "@/app/(dashboard)/mi-watchlist/_components/reglas-lista";
import type { ApiRule } from "@/app/(dashboard)/mi-watchlist/_hooks/watchlist-rule-types";

const RULE = {
  id: 42,
  nombre: "SAP",
  keyword: "SAP",
  cpv: null,
  min_importe: null,
  ccaa: null,
  frequency: "daily",
  active: true,
  match_count: 7,
  email: null,
} as ApiRule;

function montar(ultimaActiva: boolean) {
  const onDelete = vi.fn();
  const onUpdate = vi.fn();
  render(
    <TooltipProvider>
      <ReglaCard rule={RULE} ultimaActiva={ultimaActiva} onUpdate={onUpdate} onEdit={vi.fn()} onDelete={onDelete} />
    </TooltipProvider>,
  );
  return { onDelete, onUpdate };
}

describe("ReglaCard · eliminar", () => {
  it("no borra al primer clic: pide confirmación y Cancelar la retira", () => {
    const { onDelete } = montar(false);

    fireEvent.click(screen.getByRole("button", { name: "Eliminar regla" }));
    expect(onDelete).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Eliminarla no se puede deshacer.");

    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it("confirmar borra la regla", () => {
    const { onDelete } = montar(false);

    fireEvent.click(screen.getByRole("button", { name: "Eliminar regla" }));
    fireEvent.click(screen.getByRole("button", { name: "Sí, eliminar" }));

    expect(onDelete).toHaveBeenCalledWith(42);
  });

  it("si es la única activa avisa del resumen y deja desactivarla en vez de borrarla", () => {
    const { onDelete, onUpdate } = montar(true);

    fireEvent.click(screen.getByRole("button", { name: "Eliminar regla" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Es tu única regla activa");
    expect(screen.getByRole("alert")).toHaveTextContent("resumen diario");

    fireEvent.click(screen.getByRole("button", { name: "Desactivar" }));
    expect(onDelete).not.toHaveBeenCalled();
    expect(onUpdate).toHaveBeenCalledWith(42, expect.objectContaining({ active: false }));
  });
});

describe("ReglaCard · qué filtra", () => {
  it("enseña todos los criterios con su nombre, no con su código", () => {
    render(
      <TooltipProvider>
        <ReglaCard
          rule={{
            ...RULE,
            nombre: "Nube en Aragón",
            keyword: null,
            tecnologia: "CLOUD_INFRA",
            organo: "Ayuntamiento de Alcañiz",
            ccaa: "Aragon",
            procedimiento: "6",
            tipo_contrato: "2",
            banda_min: "Atractiva",
            plazo_min_dias: 15,
            max_importe: 500000,
            provincia: "Teruel",
            cierre_desde: "2020-01-01",
            cierre_hasta: "2020-12-31",
            match_count: 1,
          }}
          catalogos={{
            procedimiento: [{ codigo: "6", etiqueta: "Contrato menor", descripcion: "" }],
            tipo_contrato: [{ codigo: "2", etiqueta: "Servicios", descripcion: "" }],
            provincia: [],
          }}
          onUpdate={vi.fn()}
          onEdit={vi.fn()}
          onDelete={vi.fn()}
        />
      </TooltipProvider>,
    );
    expect(screen.getByRole("heading", { name: "Nube en Aragón" })).toBeInTheDocument();
    // La cifra y su palabra van en nodos distintos: se mira el párrafo entero.
    expect(screen.getByText((_, nodo) => nodo?.tagName === "P" && nodo.textContent === "1 abierta")).toBeVisible();
    for (const valor of [
      "Infraestructura, cloud y redes",
      "Ayuntamiento de Alcañiz",
      "Aragón",
      "Contrato menor",
      "Servicios",
      "Atractiva o mejor",
      "15 días",
      /^500\.000/,
      "Teruel",
      // Una ventana pasada no volverá a avisar.
      "del 1 ene 2020 al 31 dic 2020 (ya pasó)",
    ]) {
      expect(screen.getByText(valor)).toBeInTheDocument();
    }
  });

  describe("ReglaCard · equipo", () => {
    afterEach(() => vi.unstubAllGlobals());

    /** Una regla de otra persona, con Ana de responsable y su último aviso revisado. */
    function montarEquipo(equipo: Partial<NonNullable<ApiRule["equipo"]>> = {}, role = "member") {
      const qc = new QueryClient();
      // La 9 va delante para que la activa no sea la de la regla.
      qc.setQueryData(organizationKeys.all, [
        { id: 9, role: "member", is_personal: false },
        { id: 7, role, is_personal: false },
      ]);
      const rule: ApiRule = {
        ...RULE,
        visibility: "organization",
        organization_id: 7,
        equipo: {
          propia: false,
          suscrita: false,
          solo_urgentes: false,
          escalado: false,
          responsable_id: 18,
          responsable_nombre: "Ana",
          soy_responsable: false,
          ultimo_aviso: 12,
          revisada: true,
          ...equipo,
        },
      };
      const enviar = vi.fn().mockResolvedValue(new Response("{}"));
      vi.stubGlobal("fetch", enviar);
      render(
        <QueryClientProvider client={qc}>
          <TooltipProvider>
            <ReglaCard rule={rule} onUpdate={vi.fn()} onEdit={vi.fn()} onDelete={vi.fn()} />
          </TooltipProvider>
        </QueryClientProvider>,
      );
      return enviar;
    }

    it("permite suscribirse al cierre próximo sin editar ni pausar la regla de otra persona", async () => {
      const enviar = montarEquipo();
      expect(screen.getByText(/Responsable: Ana · Revisión confirmada/)).toBeInTheDocument();
      expect(screen.queryByRole("switch")).toBeNull();
      expect(screen.queryByRole("button", { name: "Editar regla" })).toBeNull();
      expect(enviar).not.toHaveBeenCalled();
      fireEvent.click(await screen.findByRole("button", { name: "Solo urgentes" }));
      await waitFor(() => expect(enviar).toHaveBeenCalledTimes(1));
      expect(enviar.mock.calls[0][0]).toBe("/api/v1/watchlist/rules/42/equipo");
      expect(JSON.parse(enviar.mock.calls[0][1].body)).toEqual({ accion: "urgentes", organization_id: 7 });
    });

    const MIA = { suscrita: true, responsable_id: 5, soy_responsable: true, revisada: false };
    const SIN_NADIE = { suscrita: true, responsable_id: null, responsable_nombre: null };

    it.each([
      ["Confirmar revisión", MIA, { accion: "revisar", ultimo_aviso: 12 }],
      ["Dejar la revisión", MIA, { accion: "soltar" }],
      ["Me encargo", SIN_NADIE, { accion: "asumir" }],
    ])("«%s» manda su acción en la organización de la regla", async (boton, equipo, cuerpo) => {
      const enviar = montarEquipo(equipo);
      fireEvent.click(screen.getByRole("button", { name: boton }));
      await waitFor(() => expect(enviar).toHaveBeenCalledTimes(1));
      expect(JSON.parse(enviar.mock.calls[0][1].body)).toEqual({ ...cuerpo, organization_id: 7 });
    });

    it("con otra persona de responsable no se ofrece encargarse ni confirmar por ella", () => {
      montarEquipo({ suscrita: true, revisada: false });
      expect(screen.getByRole("button", { name: "Darme de baja" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Me encargo" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Confirmar revisión" })).toBeNull();
    });

    it("con rol de lectura se ve quién responde, sin ningún botón de equipo", () => {
      montarEquipo(MIA, "viewer");
      expect(screen.getByText(/Responsable: Tú · Pendiente de revisión/)).toBeInTheDocument();
      expect(screen.queryByRole("group", { name: "Alerta de equipo" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Confirmar revisión" })).toBeNull();
    });
  });

  it("los avisos se pausan con un interruptor que dice su estado", () => {
    const { onUpdate } = montar(false);
    const interruptor = screen.getByRole("switch", { name: "Avisos de SAP" });
    expect(interruptor).toBeChecked();
    fireEvent.click(interruptor);
    expect(onUpdate).toHaveBeenCalledWith(42, expect.objectContaining({ active: false }));
  });
});

describe("ReglasLista · ninguna activa", () => {
  function lista(activas: boolean[]) {
    const rules = activas.map((active, i) => ({ ...RULE, id: i + 1, active }));
    render(
      <TooltipProvider>
        <ReglasLista rules={rules} loading={false} onUpdate={vi.fn()} onEdit={vi.fn()} onDelete={vi.fn()} />
      </TooltipProvider>,
    );
  }

  it("con reglas pero todas pausadas, dice que no llega el resumen", () => {
    lista([false, false]);
    expect(screen.getByRole("status")).toHaveTextContent("Ninguna regla activa");
    expect(screen.getByRole("status")).toHaveTextContent("resumen diario");
  });

  it("con alguna activa no avisa", () => {
    lista([true, false]);
    expect(screen.queryByText("Ninguna regla activa")).toBeNull();
  });
});
