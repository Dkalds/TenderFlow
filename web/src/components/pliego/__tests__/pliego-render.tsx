import * as React from "react";
import { render } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";

export const renderConQuery = (ui: React.ReactElement) => render(ui, { wrapper: conProveedores() });

type Ruta = [patron: RegExp, cuerpo: unknown, status?: number];

/** `fetch` doble que responde según la primera ruta que case con la URL. */
export const fetchPorRuta = (...rutas: Ruta[]) =>
  servir((url) => {
    const ruta = rutas.find(([patron]) => patron.test(url));
    return ruta ? respuesta(ruta[2] ?? 200, ruta[1]) : respuesta(404, { detail: `sin doble para ${url}` });
  });
