import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { CalibracionBajaBlock } from "@/components/calibracion-baja";
import { prediccionKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

const BIEN = {
  estado: "ok",
  cobertura: 0.82,
  cobertura_nominal: 0.8,
  mae_p50: 0.045,
  sesgo_p50: 0.01,
  n_evaluadas: 57,
};
const DEGRADADA = { ...BIEN, estado: "degradado", cobertura: 0.42, mae_p50: 0.15, sesgo_p50: -0.08, n_evaluadas: 41 };
const INSUFICIENTE = { ...BIEN, estado: "insuficiente", cobertura: null, mae_p50: null, sesgo_p50: null };

function pintar(data?: object) {
  const client = crearQueryClientDePrueba();
  if (data) client.setQueryData(prediccionKeys.calibracion, data);
  return render(<CalibracionBajaBlock />, { wrapper: conProveedores(client) });
}

describe("CalibracionBajaBlock", () => {
  it("mientras carga pinta el esqueleto", () => {
    expect(pintar().container.querySelector(".tf-shimmer")).not.toBeNull();
  });

  it("sin datos suficientes dice cuántas lleva evaluadas y qué se sirve mientras tanto", () => {
    pintar({ ...INSUFICIENTE, n_evaluadas: 12, regimen_servido: "baseline" });
    expect(screen.getByText("Datos insuficientes")).toBeInTheDocument();
    expect(screen.getByText(/12 evaluadas hasta ahora/)).toBeInTheDocument();
    expect(screen.getByText(/No hay modelo activo/)).toBeInTheDocument();
  });

  it("sin ninguna evaluada no da un recuento", () => {
    pintar({ ...INSUFICIENTE, n_evaluadas: 0 });
    expect(screen.getByText("Datos insuficientes")).toBeInTheDocument();
    expect(screen.queryByText(/evaluadas hasta ahora/)).not.toBeInTheDocument();
  });

  it("bien calibrado enseña cobertura, MAE y sesgo del modelo entrenado", () => {
    pintar({ ...BIEN, regimen_servido: "modelo" });
    for (const texto of [
      "Bien calibrado",
      "82,0%",
      /nominal 80,0%/,
      /MAE p50: 4,5%/,
      /Sesgo p50: \+1,0%/,
      "57 licitaciones evaluadas",
      /Origen: modelo entrenado/,
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.queryByText(/No hay modelo activo/)).not.toBeInTheDocument();
  });

  it("degradado avisa de que los rangos son menos fiables", () => {
    pintar(DEGRADADA);
    for (const texto of ["Calibración degradada", "42,0%", /Sesgo p50: -8,0%/, /menos fiables de lo que indican/]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
  });

  it("si lo servido es la estimación histórica, la degradación se le atribuye a ella y no a un modelo", () => {
    pintar({ ...DEGRADADA, regimen_servido: "baseline" });
    expect(screen.getByText(/Origen: estimación histórica/)).toBeInTheDocument();
    expect(screen.getByText(/No hay modelo activo/)).toBeInTheDocument();
  });
});
