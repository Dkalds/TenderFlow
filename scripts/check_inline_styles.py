"""Ratchet de atributos ``style`` en el JSX que llega al navegador (C2.8).

C2.8: ``style-src`` va sin ``'unsafe-inline'`` en producción desde el
2026-12-02 (nonce donde la página lo lleva; solo ``'self'`` en lo
prerenderizado). Un atributo ``style`` que llegue en el HTML del servidor, o un
``<style>`` sin nonce, **no se aplica**: la pantalla se rompe en producción, y
en desarrollo, que conserva ``'unsafe-inline'``, no se ve.

Qué bloquea de verdad
---------------------

Medido el 2026-12-01: build de producción, BD sembrada
(``scripts/seed_dev.py --with-predicciones``), ``style-src 'self' 'nonce-…'``
(``'self'`` solo en lo prerenderizado, que no puede llevar nonce) y Playwright
escuchando ``securitypolicyviolation`` en 36 URL, en claro y en oscuro, frente
a la política actual, que da cero violaciones de estilo.

1. **Lo que React pinta en el cliente no viola.** Aplica ``style`` por CSSOM, que
   ``style-src`` no gobierna: recharts, los heatmaps, los tooltips y cualquier
   componente que se pinte tras pedir sus datos en el navegador dieron cero.
2. **El atributo ``style`` en el HTML del servidor sí**, y React no lo vuelve a
   aplicar al hidratar. Una custom property puesta con ``style`` es un
   atributo ``style``: también se bloquea. Todo lo propio que se vio violar ya
   va en clases (2026-12-01): ``--console-stat-columns`` de ``StatStrip`` (la
   rejilla de KPI pasaba a una columna), los ``<col style>``, la altura y la
   banda de las filas de /detalle (la tabla se desmontaba), el ancho de
   ``console-rail`` y la caja del logo (todas las pantallas), la altura de
   ``PanelLoading`` y de los esqueletos de Competencia, la opacidad de
   ``RadarEsqueleto`` y ``--hitos`` de la ficha.
3. **Lo que este script no puede contar**, porque no es JSX del repo:

   - el ``<style>`` que sonner inyecta al importarse (sin opción de nonce):
     sin más, el toaster perdía ``position: fixed`` y ningún toast se veía.
     ``toaster-sonner.tsx`` importa ya ``sonner/dist/styles.css`` como hoja de
     la app, y con ella el toast sale idéntico píxel a píxel, en claro y en
     oscuro, con las dos políticas. Lo que queda es la violación: el
     ``<style>`` inyectado se sigue bloqueando, dos veces por carga de página;
   - resuelto: el ``<style>`` de next-themes en las páginas prerenderizadas,
     que inyectaba ``disableTransitionOnChange``; el layout público ya no lo
     pide, y las públicas solo violan por el ``color:transparent`` de abajo;
   - resuelto: el ``<style>`` de ``app/global-error.tsx``. Forzando un fallo
     del layout raíz, con nonce la página salía sin estilos (fondo de la app,
     botón sin color); su hoja es ahora ``global-error.css`` y sale idéntica
     píxel a píxel con las dos políticas;
   - los atributos de Radix (``pointer-events:none`` de ``Select.Value``,
     ``outline:none`` y ``animation-duration:0s`` de Tabs, el oculto visual) y
     el ``color:transparent`` de ``next/image``: constantes de la librería, sin
     daño visible, pero violarían en cada carga.

Las imágenes de ``next/og`` (``opengraph-image.tsx``) se renderizan a PNG en el
servidor y no llegan al DOM: no cuentan.

Este control cuenta los atributos ``style`` del JSX que sí llega al navegador,
y el número **solo puede bajar**: cada uno es un candidato a romper una
pantalla en cuanto se renderice en servidor, y qué se renderiza en servidor
cambia con cada prefetch (S7.1). Los que quedan hoy se pintan en el cliente
(por CSSOM, que ``style-src`` no gobierna) y la medición no los vio violar.

Para repetir la medición: en ``web/src/proxy.ts``, ``style-src 'self'
'report-sample'`` más ``'nonce-${nonce}'`` cuando haya nonce; ``npm run build``
y ``npm run start`` con la API y la BD sembrada (como el job ``frontend-e2e-partes``);
y en Playwright un ``addInitScript`` que guarde los ``securitypolicyviolation``
de ``document``. ``'report-sample'`` da los 40 primeros caracteres de cada
estilo bloqueado, que es lo que identifica el componente.

Uso::

    python scripts/check_inline_styles.py
    python scripts/check_inline_styles.py --listar
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_WEB_SRC = _REPO_ROOT / "web" / "src"

#: Atributos `style={...}` en JSX: el literal `style={{…}}` y la expresión
#: `style={estilo}`. No cuenta `<style>` (elemento): un nonce lo cubre si se le
#: pone, y el único del repo sin él (`global-error.tsx`) está en el docstring.
_STYLE_ATTR = re.compile(r"\bstyle=\{")

#: `ImageResponse` de `next/og` pinta un PNG en el servidor: su JSX no llega al
#: DOM del navegador y la CSP de la página no lo ve. Se exige el import, no la
#: mención: un comentario que nombre `next/og` no saca un fichero del conteo.
_RENDER_A_IMAGEN = re.compile(r"""from\s+["']next/og["']""")

#: Techo vigente. Medido el 2026-09-06 (94) y bajado hasta 63 el 2026-10-09
#: (el historial está en `git log -p` de este fichero). El 2026-12-01 pasó a 49
#: al contar lo que de verdad ata la política: salen los 23 de las imágenes
#: `next/og` y entran 9 `style={expr}` que el patrón anterior no veía. Ese mismo
#: día (43), con la tabla de /detalle y la rejilla de `StatStrip` en clases, y
#: después (41), con el rail y el logo. El 2026-12-02 (36), con los esqueletos
#: y `--hitos`, y (34) al retirar dos `style` en componentes del dashboard. El
#: 2026-12-21 (32), con el mapa por comunidades en SVG propio, y (28) con las
#: barras de la puntuación y de la baja esperada en SVG. El 2026-12-30 (25), con
#: el rediseño de las pantallas. El 2026-12-31 (23), con el de la ficha y el de
#: Oportunidades, y (21) al salir del Resumen los gráficos de publicaciones. El
#: 2027-01-01 (14), con el rediseño de Mercado, y (11) con el de Competencia.
#: **Solo puede bajar.**
#:
#: Subirlo es añadir un atributo `style` que, si alguna vez se pinta en
#: servidor, la CSP de producción no aplicará; eso no se hace de pasada.
MAX_ESTILOS_INLINE = 11


def contar() -> dict[str, int]:
    """`{ruta relativa: ocurrencias}` de los ficheros con estilos inline."""
    conteo: dict[str, int] = {}
    for fichero in sorted(_WEB_SRC.rglob("*.tsx")):
        fuente = fichero.read_text(encoding="utf-8")
        if _RENDER_A_IMAGEN.search(fuente):
            continue
        n = len(_STYLE_ATTR.findall(fuente))
        if n:
            conteo[fichero.relative_to(_REPO_ROOT).as_posix()] = n
    return conteo


def main() -> int:
    conteo = contar()
    total = sum(conteo.values())

    if "--listar" in sys.argv:
        for ruta, n in sorted(conteo.items(), key=lambda par: -par[1]):
            print(f"  {n:>3}  {ruta}")
        print()

    print(f"Estilos inline en JSX: {total} en {len(conteo)} ficheros (techo {MAX_ESTILOS_INLINE}).")

    if total > MAX_ESTILOS_INLINE:
        print(
            f"\nERROR: {total - MAX_ESTILOS_INLINE} estilo/s inline nuevo/s. "
            "`style-src` no lleva `'unsafe-inline'` en producción (C2.8): si se "
            "pinta en servidor, no se aplica. Usá una clase de Tailwind (con un valor "
            "calculado, una tabla de clases literales) o un atributo de "
            "presentación SVG; una custom property puesta con `style` sigue "
            "siendo un atributo `style`.",
            file=sys.stderr,
        )
        return 1

    if total < MAX_ESTILOS_INLINE:
        print(f"\nEl techo se puede bajar a {total}: actualizá MAX_ESTILOS_INLINE en este script.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
