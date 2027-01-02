"""F5.1 a F5.4 — avisos con nombre, en vez de «algo cambió».

La campana tenía dos tipos de aviso —vencimiento y coincidencia de regla— y
un genérico «este expediente ha cambiado». Ese genérico es el problema: un
plazo ampliado nueve días, una anulación y una corrección de importe llegan
con el mismo texto, así que quien recibe tres al día deja de abrirlos, y el
que importaba se pierde con los otros dos.

Este módulo pone nombre a lo que pasó. Es **puro**: recibe el estado anterior
y el nuevo y devuelve el subtipo y su texto. Ni consulta ni escribe, así que
se prueba entero sin BD y el mismo juicio vale para la campana, el digest y
«qué cambió desde tu última visita».

La regla que evita el peor fallo
--------------------------------
Un cambio que no encaja en ningún subtipo **cae al genérico**, no se descarta.
Perder un aviso por no saber nombrarlo sería peor que el problema que este
módulo resuelve.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Final, Literal, TypedDict, get_args

from shared.dates import instante_de_plazo, plazo_presentacion
from shared.estados import ESTADOS_CERRADOS
from shared.numeric import FLOAT_REL_TOL_HISTORIAL, formatear_euros, values_equal

if TYPE_CHECKING:
    from db.events import Seguidor

#: Vocabulario cerrado de avisos. Los cuatro primeros son los que F5.3 nombra;
#: `documento_nuevo` es F5.1 y `cambio` es el cajón.
SubtipoAviso = Literal[
    "anulado",
    "desierto",
    "plazo_ampliado",
    "plazo_acortado",
    "importe_corregido",
    "adjudicado",
    "documento_nuevo",
    "basado_nuevo",
    "cambio",
]

#: Se deriva del `Literal` en vez de repetirlo: una lista paralela es lo
#: primero que se queda vieja, y aquí el precio de que se quede vieja es que un
#: subtipo nuevo degrade al cajón `cambio` en `etiqueta_de` sin que nada falle.
#: Es el idioma que ya usa `services/pursuits_reglas.py`.
SUBTIPOS: Final[tuple[str, ...]] = get_args(SubtipoAviso)

#: Etiqueta corta por subtipo, para agrupar el digest y para el icono. El texto
#: **con los datos concretos** lo compone `clasificar_cambio`; esto es sólo el
#: nombre de la clase de aviso.
CATALOGO_AVISOS: Final[dict[str, str]] = {
    "anulado": "Expediente anulado",
    "desierto": "Declarado desierto",
    "plazo_ampliado": "Plazo ampliado",
    "plazo_acortado": "Plazo acortado",
    "importe_corregido": "Importe corregido",
    "adjudicado": "Expediente adjudicado",
    "documento_nuevo": "Documento nuevo",
    "basado_nuevo": "Contrato basado nuevo",
    "cambio": "Cambio en el expediente",
}

#: `ANUL` es la anulación por el órgano. El desierto no tiene código propio en
#: PLACSP: llega en el resultado, que es lo que mira :data:`SIN_ADJUDICAR`.
_ESTADO_ANULADO = "ANUL"
_ESTADO_ADJUDICADO = "ADJ"


@dataclass(frozen=True, slots=True)
class Aviso:
    """Un cambio ya clasificado, listo para la campana."""

    subtipo: SubtipoAviso
    #: Titular con el dato concreto: «Plazo ampliado al 12/10».
    titulo: str
    #: Segunda línea, cuando aporta. `None` si el titular ya lo dice todo.
    detalle: str | None = None


_NADIE = "El órgano no adjudicó a nadie."
#: El aviso de cada motivo de cierre sin adjudicar (``shared.dto.MotivoSinAdjudicar``).
SIN_ADJUDICAR: Final[dict[str, Aviso]] = {
    "desierto": Aviso("desierto", "Declarado desierto", _NADIE),
    "desistimiento": Aviso("anulado", "El órgano desistió de contratar", _NADIE),
    "renuncia": Aviso("anulado", "El órgano renunció a contratar", _NADIE),
    "sin_adjudicar": Aviso("desierto", "Cerrado sin adjudicar", _NADIE),
}


def aviso_de_cierre(anterior: object, actual: object, resultado: object) -> Aviso | None:
    """El aviso del cambio de estado que cierra un expediente sin adjudicarlo; ``None`` si no lo es.

    Solo ese cambio: ``resultado`` es el de hoy, y lo lleva también el expediente que se
    reabre después, o el que pasa de adjudicado a resuelto y ya se había contado.

    shortcut: si se adjudicó y la renuncia llegó con el paso a resuelto, sale como un
    cambio de estado cualquiera; guardar cuándo se supo cada resultado si lo echan en falta.
    """
    if str(anterior or "").upper() in ESTADOS_CERRADOS:
        return None
    if str(actual or "").upper() not in ESTADOS_CERRADOS:
        return None
    return SIN_ADJUDICAR.get(str(resultado or ""))


def destino_por_organizacion(seguidores: Sequence[Seguidor]) -> dict[int, dict[str, object]]:
    """Lo que el payload dice de a quién va el aviso, por organización.

    ``seguidores`` sin repetir y solo por id (ADR-030): el despachador resuelve el
    correo. Sin id o sin organización no hay bandeja que lo lea. ``personal``, que lo
    deja fuera del webhook del equipo, si ahí nadie lo sigue a la vista de los demás.
    """
    destinos: dict[int, dict[str, object]] = {}
    for organization_id in sorted({o for s in seguidores if (o := s["organization_id"])}):
        suyos = [
            s
            for s in seguidores
            if s["organization_id"] == organization_id and s["user_id"] is not None
        ]
        if not suyos:
            continue
        ids = dict.fromkeys(s["user_id"] for s in suyos)
        destinos[organization_id] = {
            "organization_id": organization_id,
            "seguidores": [{"organization_id": organization_id, "user_id": u} for u in ids],
            **({"personal": True} if all(s["privado"] for s in suyos) else {}),
        }
    return destinos


def etiqueta_de(subtipo: str) -> str:
    """Nombre de la clase de aviso. Un subtipo desconocido se degrada al
    genérico en vez de mostrarse en crudo."""
    return CATALOGO_AVISOS.get(subtipo, CATALOGO_AVISOS["cambio"])


def _fecha_corta(iso: object) -> str:
    """`12/10/2026` a partir de un ISO. El texto lo lee una persona."""
    texto = str(iso or "")[:10]
    partes = texto.split("-")
    return f"{partes[2]}/{partes[1]}/{partes[0]}" if len(partes) == 3 else texto


def texto_plazo(fecha: date, hora: str | None, *, corta: bool = False) -> str:
    dia = _fecha_corta(fecha) if corta else fecha.isoformat()
    return f"{dia} a las {hora} (hora peninsular)" if hora else dia


def _cambio_plazo(antes: object, despues: object) -> Aviso | None:
    # Solo importa lo publicado, no si hoy sigue abierto.
    viejo = plazo_presentacion(antes, hoy=date.min)
    nuevo = plazo_presentacion(despues, hoy=date.min)
    if not viejo.fecha or not nuevo.fecha:
        return None
    anterior = texto_plazo(viejo.fecha, viejo.hora, corta=True)
    actual = texto_plazo(nuevo.fecha, nuevo.hora, corta=True)
    if viejo.fecha != nuevo.fecha:
        ampliado = nuevo.fecha > viejo.fecha
    else:
        inicio, fin = instante_de_plazo(antes), instante_de_plazo(despues)
        if inicio == fin:
            return None
        if inicio is None or fin is None:
            # Publicar o retirar la hora no dice en qué sentido se movió el plazo.
            return Aviso("cambio", f"Plazo actualizado: {actual}", f"Antes: {anterior}.")
        ampliado = fin > inicio
    return Aviso(
        "plazo_ampliado" if ampliado else "plazo_acortado",
        f"Plazo {'ampliado' if ampliado else 'acortado'} al {actual}",
        f"Antes cerraba el {anterior}.",
    )


#: Campos que una fuente empieza a dar cuando su conector aprende a leerlos.
_CAMPOS_DE_RELLENO = frozenset(
    {"descripcion", "fecha_inicio", "fecha_fin", "duracion_valor", "duracion_unidad"}
)


def rellena_un_hueco(campo: str, anterior: Mapping[str, object]) -> bool:
    """¿El campo solo pasa de vacío a tener dato? Es ingesta nuestra, no un cambio del órgano."""
    if campo not in anterior or anterior[campo] not in (None, ""):
        return False
    # El plazo, solo en TED: un aviso suyo no se edita, así que la fecha ya estaba y no se leía.
    # En las demás fuentes, que aparezca es el órgano abriendo el plazo.
    return campo in _CAMPOS_DE_RELLENO or (
        campo == "fecha_limite" and str(anterior.get("id_externo")).startswith("ted:")
    )


def clasificar_cambio(
    anterior: dict[str, Any],
    actual: dict[str, Any],
    changed_fields: list[str] | None = None,
) -> Aviso:
    """Pone nombre a lo que cambió entre dos versiones del expediente.

    ``changed_fields`` es lo que ya guarda ``licitaciones_history``; se usa
    como pista, pero la decisión se toma comparando los valores, porque un
    campo puede estar listado como cambiado y haber vuelto a su valor anterior.

    ``actual["resultado"]`` es por qué se cerró sin adjudicar (``MotivoSinAdjudicar``),
    si la fuente lo dice: no es una columna del expediente, lo añade quien llama.

    El orden importa: **primero lo terminal** (anulado, desierto, adjudicado),
    porque un expediente que se anula normalmente cambia también de fecha y de
    importe, y avisar de «importe corregido» cuando lo que ha pasado es que se
    ha anulado sería exacto y completamente inútil.
    """
    campos = set(changed_fields or [])
    estado_nuevo = str(actual.get("estado") or "").strip().upper()
    estado_viejo = str(anterior.get("estado") or "").strip().upper()

    if estado_nuevo != estado_viejo:
        # Antes que el estado, que en PLACSP es «resuelta» tanto si hubo ganador como si
        # no. Solo cuando la fuente lo dice (`resultados_sin_adjudicar`), nunca deducido
        # de «adjudicado sin adjudicatario», que también es un hueco de ingesta.
        # Un SDA vivo (`db.sql_fragments.admite_empresas_sql`) no acaba aquí, ni desierto.
        vivo = actual.get("admite_empresas")
        resultado = None if vivo else actual.get("resultado")
        if aviso := aviso_de_cierre(estado_viejo, estado_nuevo, resultado):
            return aviso
        if estado_nuevo == _ESTADO_ANULADO:
            return Aviso("anulado", "Expediente anulado", "Ya no se puede presentar oferta.")
        if estado_nuevo == _ESTADO_ADJUDICADO:
            if vivo:
                return Aviso(
                    "cambio",
                    "Ya hay empresas admitidas",
                    "Se puede entrar mientras dure el sistema dinámico.",
                )
            return Aviso("adjudicado", "Expediente adjudicado")

    if aviso := _cambio_plazo(anterior.get("fecha_limite"), actual.get("fecha_limite")):
        return aviso

    importe_viejo = anterior.get("importe")
    importe_nuevo = actual.get("importe")
    if importe_nuevo is not None and importe_viejo is not None:
        # `values_equal` y no una tolerancia absoluta propia: `anterior` puede
        # ser un snapshot de cuando `licitaciones.importe` era `real` (float4,
        # hasta v156), con la cota del historial. La medida en producción es
        # ~5e-6 **relativa**, o sea ~5 € en un contrato de 1 M€: contra un
        # 0,005 € absoluto, cada expediente grande con historial producía un
        # «Importe corregido a 1.000.000 € — Antes era 1.000.000 €» y, como
        # esta función devuelve al primer acierto, tapaba el aviso genérico
        # que sí habría nombrado el campo que cambió de verdad.
        try:
            distinto = not values_equal(
                float(importe_viejo), float(importe_nuevo), rel_tol=FLOAT_REL_TOL_HISTORIAL
            )
        except (TypeError, ValueError):
            distinto = False
        if distinto:
            return Aviso(
                "importe_corregido",
                f"Importe corregido a {formatear_euros(importe_nuevo)}",
                f"Antes era {formatear_euros(importe_viejo)}.",
            )

    return aviso_generico(campos)


def aviso_generico(campos: Iterable[str]) -> Aviso:
    """El cajón. Lleva los campos para decir al menos qué tocaron, en vez de «algo cambió»."""
    return Aviso("cambio", "Cambio en el expediente", ", ".join(sorted(campos)[:5]) or None)


#: Los mismos nombres que `TIPO_LABELS` de `web/src/components/documentos-block.tsx`:
#: el titular llega a la campana y al correo, y el valor de BD (`technical`) no
#: es castellano.
_NOMBRE_DOCUMENTO: dict[str, str] = {
    "legal": "Pliego administrativo (PCAP)",
    "technical": "Pliego técnico (PPT)",
    "additional": "Documento adicional",
    "acta": "Acta",
}


def aviso_documento_nuevo(tipo_documento: str | None) -> Aviso:
    """F5.1 — un adjunto nuevo en un expediente seguido.

    El tipo va en el titular porque decide si hay que dejarlo todo: un pliego
    publicado después del anuncio, una rectificación o las respuestas a
    consultas no piden lo mismo.
    """
    tipo = (tipo_documento or "").strip()
    nombre = _NOMBRE_DOCUMENTO.get(tipo, tipo)
    return Aviso(
        "documento_nuevo",
        f"Documento nuevo: {nombre}" if nombre else "Documento nuevo en el expediente",
        "Publicado después del anuncio.",
    )


def aviso_basado_nuevo(titulo: str) -> Aviso:
    """Un contrato basado que su fuente enlaza con el marco o el SDA que se sigue."""
    return Aviso("basado_nuevo", "Contrato basado nuevo", titulo)


# ── Contratos de un segmento que vencen ──────────────────────────────────────


class Adjudicataria(TypedDict):
    """Quién tiene el contrato, o uno de sus lotes."""

    empresa: str | None
    #: El importe de su adjudicación, sin IVA. No se suma el de varias: una UTE
    #: repite el del contrato en cada miembro.
    importe_adjudicado: float | None


class ContratoQueVence(TypedDict):
    """Un contrato de ``renovacion.en_segmento``, tal como viaja en el evento."""

    licitacion_id: str
    titulo: str | None
    organo: str | None
    adjudicatarias: list[Adjudicataria]
    fecha_fin: str
    #: ``real`` o cómo se calculó (``db.sql_fragments.FECHA_FIN_ORIGEN_SQL``).
    fecha_fin_origen: str
    ventana_meses: int


#: Con qué se calculó la fecha de fin, para decirlo al lado de ella.
_ORIGEN_FECHA_FIN: dict[str, str] = {
    "real": "publicada",
    "estimada_inicio": "calculada: inicio más duración",
    "estimada_adjudicacion": "calculada: adjudicación más duración",
}
#: Adjudicatarias que se nombran; de las demás se dice cuántas son.
_MAX_ADJUDICATARIAS = 2


def quien_lo_tiene(contrato: ContratoQueVence) -> str:
    """«Lo tiene Empresa (120.000 € sin IVA)», o «adjudicataria sin dato»."""
    nombradas = [a for a in contrato["adjudicatarias"] if a["empresa"]]
    if not nombradas:
        return "Adjudicataria sin dato"
    partes = [
        f"{a['empresa']} "
        + (
            "(importe sin dato)"
            if a["importe_adjudicado"] is None
            else f"({formatear_euros(a['importe_adjudicado'])} sin IVA)"
        )
        for a in nombradas[:_MAX_ADJUDICATARIAS]
    ]
    if resto := len(nombradas) - len(partes):
        partes.append(f"{resto} más")
    lista = partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} y {partes[-1]}"
    return f"Lo {'tiene' if len(nombradas) == 1 else 'tienen'} {lista}"


def cuando_acaba(contrato: ContratoQueVence) -> str:
    """«Acaba el 01/03/2027 (publicada)»: la fecha, siempre con su origen."""
    origen = _ORIGEN_FECHA_FIN.get(contrato["fecha_fin_origen"], "origen sin dato")
    return f"Acaba el {_fecha_corta(contrato['fecha_fin'])} ({origen})"


def _recortar(texto: str, largo: int) -> str:
    return texto if len(texto) <= largo else texto[: largo - 1].rstrip() + "…"


#: Contratos que se cuentan en el cuerpo de la campana; el resto, en el enlace.
CONTRATOS_EN_CAMPANA = 3


def titular_de_vencimientos(total: int) -> str:
    """El titular del aviso de un segmento.

    Corto a propósito: detrás va el nombre de la regla y el menú de la campana
    corta a unos 45 caracteres. Cuándo acaba cada uno lo dice el cuerpo.
    """
    return "Un contrato por vencer" if total == 1 else f"{total} contratos por vencer"


def detalle_de_vencimientos(contratos: Sequence[ContratoQueVence], total: int) -> str:
    """Los primeros contratos, uno por línea, y cuántos quedan sin contar.

    Cuándo y quién van delante: la bandeja enseña dos líneas del cuerpo.
    """
    lineas = [
        f"{cuando_acaba(c)}. {_recortar(quien_lo_tiene(c), 110)}: "
        f"{_recortar(c['titulo'] or c['licitacion_id'], 80)} · "
        f"{_recortar(c['organo'] or 'Órgano sin dato', 60)}."
        for c in contratos[:CONTRATOS_EN_CAMPANA]
    ]
    if (resto := total - len(lineas)) > 0:
        lineas.append(f"Y {resto} más.")
    return "\n".join(lineas)
