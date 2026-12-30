import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { organizationKeys } from "@/lib/claves-raiz";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { apiResponde, cuerpoEnviado } from "@/test/respuesta-api";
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

function montar(props: Partial<React.ComponentProps<typeof ReglaCard>> = {}, client = crearQueryClientDePrueba()) {
  const onDelete = vi.fn();
  const onUpdate = vi.fn();
  render(<ReglaCard rule={RULE} onUpdate={onUpdate} onEdit={vi.fn()} onDelete={onDelete} {...props} />, {
    wrapper: conProveedores(client),
  });
  return { onDelete, onUpdate };
}
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ReglaCard", () => {
  it("eliminar pide confirmación: Cancelar la retira y solo confirmar borra", () => {
    const { onDelete } = montar();

    pulsar("Eliminar regla");
    expect(screen.getByRole("alert")).toHaveTextContent("Eliminarla no se puede deshacer.");
    pulsar("Cancelar");
    expect(screen.queryByRole("alert")).toBeNull();

    pulsar("Eliminar regla");
    expect(onDelete).not.toHaveBeenCalled();
    pulsar("Sí, eliminar");
    expect(onDelete).toHaveBeenCalledWith(42);
  });

  it("si es la única activa avisa del resumen y deja desactivarla en vez de borrarla", () => {
    const { onDelete, onUpdate } = montar({ ultimaActiva: true });

    pulsar("Eliminar regla");
    expect(screen.getByRole("alert")).toHaveTextContent("Es tu única regla activa");
    expect(screen.getByRole("alert")).toHaveTextContent("resumen diario");

    pulsar("Desactivar");
    expect(onDelete).not.toHaveBeenCalled();
    expect(onUpdate).toHaveBeenCalledWith(42, expect.objectContaining({ active: false }));
  });

  it("los avisos se pausan con un interruptor que dice su estado", () => {
    const { onUpdate } = montar();
    const interruptor = screen.getByRole("switch", { name: "Avisos de SAP" });
    expect(interruptor).toBeChecked();
    fireEvent.click(interruptor);
    expect(onUpdate).toHaveBeenCalledWith(42, expect.objectContaining({ active: false }));
  });

  it("enseña todos los criterios con su nombre, no con su código", () => {
    montar({
      rule: {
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
      },
      catalogos: {
        procedimiento: [{ codigo: "6", etiqueta: "Contrato menor", descripcion: "" }],
        tipo_contrato: [{ codigo: "2", etiqueta: "Servicios", descripcion: "" }],
        provincia: [],
      },
    });

    expect(screen.getByRole("heading", { name: "Nube en Aragón" })).toBeInTheDocument();
    for (const valor of [
      "1 abierta",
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

  it("permite suscribirse al cierre próximo sin editar ni pausar la regla de otra persona", async () => {
    const client = crearQueryClientDePrueba();
    // Sin caducidad: la organización sale de la caché y no de una petición.
    client.setQueryDefaults(organizationKeys.all, { staleTime: Infinity });
    client.setQueryData(organizationKeys.all, [{ id: 7, role: "member", is_personal: false }]);
    const enviar = apiResponde(200, {});
    const equipo = {
      propia: false,
      suscrita: false,
      solo_urgentes: false,
      escalado: false,
      responsable_id: 18,
      responsable_nombre: "Ana",
      soy_responsable: false,
      ultimo_aviso: 12,
      revisada: true,
    };
    montar({ rule: { ...RULE, visibility: "organization", organization_id: 7, equipo } }, client);

    expect(screen.getByText(/Responsable: Ana · Revisión confirmada/)).toBeInTheDocument();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("button", { name: "Editar regla" })).toBeNull();
    expect(enviar).not.toHaveBeenCalled();

    fireEvent.click(await screen.findByRole("button", { name: "Solo urgentes" }));
    await waitFor(() => expect(enviar).toHaveBeenCalledTimes(1));
    expect(enviar.mock.calls[0][0]).toBe("/api/v1/watchlist/rules/42/equipo");
    expect(cuerpoEnviado(enviar, 0)).toEqual({ accion: "urgentes", organization_id: 7 });
  });
});

describe("ReglasLista · ninguna activa", () => {
  function lista(activas: boolean[]) {
    const rules = activas.map((active, i) => ({ ...RULE, id: i + 1, active }));
    render(<ReglasLista rules={rules} loading={false} onUpdate={vi.fn()} onEdit={vi.fn()} onDelete={vi.fn()} />, {
      wrapper: conProveedores(),
    });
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
