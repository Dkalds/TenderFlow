"""El alcance de Empresa: qué frena, qué lo abriría y qué papel no llega."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from services.alcance import _Pliego, construir_alcance
from services.go_no_go import no_es_volumen
from services.normas import basta_una, misma_norma, norma_de
from shared.dto import OrganizationCapabilities
from shared.dto.condiciones import (
    CondicionesAmbito,
    CondicionesOficiales,
    RequisitoSolvenciaOficial,
)
from tests.go_no_go_comun import ficha, hecho

HOY = date(2026, 10, 15)
CIERRA = date(2026, 11, 10)


def _pliego(lic: str, **facts: Any) -> _Pliego:
    return _Pliego(lic, ficha(facts) if facts else None, None, CIERRA)


def _cert(nombre: str) -> dict[str, Any]:
    return hecho(f"Certificado {nombre}", name=nombre, scope="company")


def _volumen(importe: int) -> dict[str, Any]:
    cita = f"Volumen anual de al menos {importe} euros"
    return hecho("Volumen anual", cita=cita, amount_eur=importe)


def _alcance(pliegos: list[_Pliego], *, ofertas: Any = (), **perfil: Any) -> Any:
    return construir_alcance(
        1,
        tecnologias=["SAP", "MICROSOFT"],
        filas=[
            {
                "id_externo": p.licitacion_id,
                "titulo": p.licitacion_id,
                "importe": 100.0 * i,
                "fecha_limite": "2026-11-10",
                "tecnologia": "MICROSOFT,SAP" if i == 0 else "SAP",
            }
            for i, p in enumerate(pliegos)
        ],
        pliegos={p.licitacion_id: p for p in pliegos},
        capacidad=OrganizationCapabilities.model_validate(perfil),
        fuera_de_marco={"MARCO": "No figura entre los admitidos."},
        ofertas=ofertas,
        hoy=HOY,
    )


@pytest.mark.parametrize(
    ("declarada", "exigida", "vale"),
    [
        ("ISO 27001", "UNE-EN ISO/IEC 27001:2022", True),
        ("ISO 27001", "ISO 27017:2021", False),
        ("ENS, categoría alta", "Esquema Nacional de Seguridad (ENS) nivel medio", True),
        ("ENS, categoría media", "ENS Categoría ALTA", False),
        ("ENS, categoría media", "ENS nivel medio o alto", True),
        # «Por medio de» no es una categoría.
        ("ENS, categoría media", "ENS categoría ALTA por medio de entidad acreditada", False),
        ("ENS, categoría básica", "ENS, acreditado por medio de certificado", True),
        # El año de la edición no es otra norma.
        ("ISO 9001", "Certificado ISO 9001:2015 y experiencia desde 2010", True),
        # Si pide varias, con una no basta; si deja elegir, sí.
        ("ISO 9001", "ISO 9001 y 14001", False),
        ("ISO 9001 y 14001", "ISO 9001 e ISO 14001 o equivalentes", True),
        ("ISO 9001", "Normas ISO 9001:2015, 14001 y 27001", False),
        ("ISO 27001", "ISO 27001/27018", False),
        ("ISO 27001", "ISO/IEC 27001 o ENS", True),
        ("ISO 14001", "ISO 9001 o la 14001", True),
        ("ISO 14001", "ISO 9001 o ENS", False),
        ("ISO 27001", "ISO 27001 o certificación de conformidad con el ENS", True),
        ("ISO 14001", "ISO 9001 y/o ISO 14001", True),
        ("ISO 9001", "Al menos una de las siguientes: ISO 9001 y 14001", True),
        ("ISO 9001", "Certificado de cada una de las normas ISO 9001 y 14001", False),
        # Una «o» no salva lo que va unido con «y».
        ("ISO 9001", "ISO 9001, ISO 14001 y ENS categoría media o ISO 27001", False),
        ("ENS, categoría media", "ISO 9001 y ISO 27001 o ENS", False),
        ("ISO 9001", "ISO 9001, ENS nivel medio o ENS nivel alto", False),
        ("ISO 9001", "ISO 9001 o equivalente, ISO 14001 o equivalente", False),
        # Ni lo que va en una lista: solo une a las dos que la rodean.
        ("ISO 9001", "ISO 9001, ISO 14001 o EMAS", False),
        ("ISO 9001", "ISO 27001 o ENS, ISO 9001", False),
        ("ISO 9001", "ISO 9001:2015, ISO 14001:2015 o EMAS, ISO 45001:2018", False),
        ("ISO 9001", "Al menos dos de las siguientes: ISO 9001, ISO 14001 o ENS", False),
        ("ISO 9001", "Una de las siguientes: ISO 9001, ISO 14001; y además ENS", False),
        ("ISO 9001", "ISO 27001 y una de las siguientes: ISO 9001, ISO 14001", False),
        ("ENS, categoría media", "ENS, categoría media, o ISO 27001", True),
        # Tampoco basta una cuando la otra no es ISO ni ENS.
        ("ISO 14001", "Certificados ISO 14001 y EMAS", False),
        ("ISO 14001", "ISO 14001 o EMAS", True),
        ("ISO 9001", "ISO 9001 y UNE-EN 9100", False),
        ("ISO 9001", "ISO 9001 y PECAL 2110", False),
        # La categoría del sistema no la baja la de una de sus dimensiones, ni la de otro lote.
        ("ENS, categoría media", "ENS categoría ALTA (disponibilidad nivel medio)", False),
        ("ENS, categoría media", "ENS nivel medio en el lote 1 y nivel alto en el lote 2", False),
        ("ENS, categoría media", "ENS nivel medio o ENS nivel alto", True),
    ],
)
def test_una_norma_vale_con_cualquier_redaccion(declarada: str, exigida: str, vale: bool):
    assert misma_norma(declarada, exigida) is vale


@pytest.mark.parametrize(
    ("pide", "tiene", "estado"),
    [
        # Dos categorías sin elegir: entre una y otra no se afirma nada.
        ("ENS categoría MEDIA (se valorará categoría ALTA)", ["ENS media"], "por_comprobar"),
        ("ENS nivel medio en el lote 1 y nivel alto en el lote 2", ["ENS media"], "por_comprobar"),
        ("ENS nivel medio en el lote 1 y nivel alto en el lote 2", ["ENS básica"], "falta"),
        ("ENS nivel medio en el lote 1 y nivel alto en el lote 2", ["ENS alta"], "cumple"),
        # Un ENS sin categoría no afirma la que se pide; si falta otra norma, da igual.
        ("ENS nivel medio en el lote 1 y nivel alto en el lote 2", ["ENS"], "por_comprobar"),
        ("ENS categoría ALTA", ["Esquema Nacional de Seguridad"], "por_comprobar"),
        ("ISO 27001 y ENS alto", ["Esquema Nacional de Seguridad"], "falta"),
        # El EMAS es otra norma solo si se suma: si no, es la alternativa a la ISO 14001.
        ("ISO 9001 e ISO 14001/EMAS", ["ISO 9001", "ISO 14001"], "cumple"),
        ("ISO 9001 e ISO 14001 (EMAS)", ["ISO 9001", "ISO 14001"], "cumple"),
        ("ISO 9001, ISO 14001 o EMAS", ["ISO 9001", "ISO 14001"], "cumple"),
        ("ISO 14001 o inscripción en el registro EMAS", ["ISO 14001"], "cumple"),
        ("ISO 14001, EMAS o equivalente", ["ISO 14001"], "cumple"),
        ("ISO 14001 y EMAS", ["ISO 14001"], "falta"),
        ("ISO 14001 y EMAS", ["ISO 14001", "EMAS"], "cumple"),
        ("ISO 9001 e ISO 27001/ENS", ["ISO 9001", "ISO 27001"], "por_comprobar"),
        # La norma de quien certifica no se pide a la empresa.
        ("ISO 9001 por entidad acreditada según UNE-EN 45012", ["ISO 9001"], "cumple"),
        ("ISO 9001 por entidad acreditada según ISO/IEC 17021", ["ISO 9001"], "cumple"),
        # «Una de», con cualquier separador; con otra obligatoria detrás, no.
        ("Al menos una de las siguientes: ISO 9001; ISO 14001; ISO 27001", ["ISO 9001"], "cumple"),
        ("Al menos una: ISO 9001, ISO 14001 o ISO 27001", ["ISO 9001"], "cumple"),
        (
            "Una de las siguientes: ISO 9001 o ISO 14001 y ENS nivel medio",
            ["ISO 9001"],
            "por_comprobar",
        ),
        (
            "Una de las siguientes: ISO 9001, ISO 14001. Será obligatorio el ENS",
            ["ISO 9001"],
            "por_comprobar",
        ),
        (
            "ISO 27001 y una de las siguientes: ISO 9001, ISO 14001",
            ["ISO 27001", "ISO 9001"],
            "por_comprobar",
        ),
        # Con «o», la alternativa vale igual; sin ella, una UNE o un PECAL se piden aparte.
        ("ISO 14001 o EMAS", ["EMAS"], "cumple"),
        ("ISO 9001 y EMAS", ["ISO 9001", "ISO 14001 / EMAS"], "cumple"),
        ("ISO 9001, UNE 158301 e ISO 14001", ["ISO 9001", "ISO 14001"], "falta"),
        ("ISO 9001, ISO 14001, EMAS e ISO 50001", ["ISO 9001", "ISO 14001", "ISO 50001"], "falta"),
        ("ISO 9001 y sistema de gestión de la I+D+i UNE 166002", ["ISO 9001"], "falta"),
        ("ISO 9001, UNE 158301", ["ISO 9001"], "por_comprobar"),
        # La categoría se lee aunque se diga con rodeos.
        ("ENS, de categoría igual o superior a MEDIA", ["ENS básica"], "falta"),
        ("ENS, de categoría igual o superior a MEDIA", ["ENS alta"], "cumple"),
        ("ENS, nivel exigido: ALTO", ["ENS media"], "falta"),
        # Lo de otro lote, o lo que solo puntúa, no se sabe si hace falta.
        ("ISO 9001 (lote 1) e ISO 14001 (lote 2)", ["ISO 9001"], "por_comprobar"),
        ("ISO 9001 y se valorará ISO 14001", ["ISO 9001"], "por_comprobar"),
        ("ISO 9001 y, en su caso, ISO 14001", ["ISO 9001"], "por_comprobar"),
        ("Certificación ITILv4 Foundation", ["ITIL"], "cumple"),
        ("Certificado de registro", ["GIS"], "falta"),
    ],
)
def test_solo_se_afirma_lo_que_el_pliego_dice_claro(pide: str, tiene: list[str], estado: str):
    alcance = _alcance(
        [_pliego("A", certifications=[_cert(pide)])],
        certificaciones=[{"nombre": nombre} for nombre in tiene],
    )
    assert alcance.tecnologias[0].licitaciones[0].estado == estado


@pytest.mark.parametrize(
    ("exigida", "una"),
    [
        ("ENS categoría mediana o SGSI (ISO27001)", True),
        ("ISO 27001:2022 o ENS medio/alto", True),
        ("ENS nivel ALTO e ISO 27001", False),
        # Así las resume la ficha de casi todos los pliegos: no dice si una o todas.
        ("ENS / ISO 27001", None),
        ("ISO 9001, ISO 14001, ISO 27001", None),
        ("Normas de calidad y ambientales (ISO 9001, ISO 14001 u otras)", None),
    ],
)
def test_si_el_pliego_deja_elegir_entre_normas(exigida: str, una: bool | None):
    assert basta_una(exigida) is una


def test_defensa_no_es_el_ens():
    assert norma_de("Habilitación de Defensa") is None
    pide = ("Habilitación de Defensa", "ISO/IEC 17025 de laboratorio de ensayos")
    alcance = _alcance(
        [_pliego(nombre, certifications=[_cert(nombre)]) for nombre in pide],
        certificaciones=[{"nombre": "ENS"}],
    )
    assert [lic.estado for lic in alcance.tecnologias[0].licitaciones] == ["falta", "falta"]


@pytest.mark.parametrize(
    ("requisito", "factura", "estado"),
    [
        (
            "Volumen de negocios de 500.000 € y seguro de RC de 300.000 €",
            1_000_000,
            "por_comprobar",
        ),
        ("Volumen de negocios de 500.000 € y seguro de RC de 300.000 €", 100_000, "falta"),
        (
            "Volumen de negocios de 200.000 € y seguro de RC de 1.200.000 €",
            1_000_000,
            "por_comprobar",
        ),
        ("Volumen igual o superior a 500.000 €, seguro de RC", 1_000_000, "por_comprobar"),
        ("Volumen de negocios de 500.000 € o seguro de RC de 300.000 €", 1_000_000, "cumple"),
        ("Volumen de negocios o seguro de RC de 300.000 €", 1_000_000, "por_comprobar"),
        # Con el seguro como alternativa, no llegar a la cifra no lo decide.
        ("Volumen de negocios de 500.000 € o seguro de RC de 300.000 €", 100_000, "por_comprobar"),
        (
            "Seguro de RC de 300.000 € o volumen de negocios de 500.000 €",
            100_000,
            "por_comprobar",
        ),
        # La «o» de otra cosa no hace del seguro una alternativa.
        (
            "Volumen de 500.000 € en contratos iguales o similares y seguro de RC de 300.000 €",
            1_000_000,
            "por_comprobar",
        ),
        (
            "Volumen de negocios de 500.000 €. Alternativamente, seguro de RC de 300.000 €",
            1_000_000,
            "cumple",
        ),
        ("Volumen de negocios de 500.000 € en desarrollo de software seguro", 1_000_000, "cumple"),
        ("Facturación anual de 500.000 € en entidades de crédito", 1_000_000, "cumple"),
        ("Assegurança per import de 300.000 €", 1_000_000, "por_comprobar"),
        ("Pòlissa per import de 300.000 €", 1_000_000, "por_comprobar"),
        ("Recursos propis de 300.000 €", 1_000_000, "por_comprobar"),
        ("Seguro con cobertura mínima de 300.000 €", 1_000_000, "por_comprobar"),
        ("Disponibilidad de crédito por importe de 300.000 €", 1_000_000, "por_comprobar"),
        ("Fons propis de 300.000 €", 1_000_000, "por_comprobar"),
        ("Aval bancario por 300.000 €", 1_000_000, "por_comprobar"),
        ("Activo corriente de 300.000 €", 1_000_000, "por_comprobar"),
    ],
)
def test_facturar_no_acredita_un_seguro(requisito: str, factura: int, estado: str):
    alcance = _alcance(
        [_pliego("A", economic_solvency=[hecho(requisito)])],
        facturacion=[{"ejercicio": 2025, "importe_eur": factura}],
    )
    assert alcance.tecnologias[0].licitaciones[0].estado == estado


def test_cada_concurso_es_una_ventana_y_solo_se_apaga_con_motivo():
    alcance = _alcance(
        [
            _pliego("CUMPLE", certifications=[_cert("ISO/IEC 27001")]),
            _pliego("FALTA", certifications=[_cert("ENS categoría ALTA")]),
            _pliego("SIN-LEER"),
            _pliego("MARCO", certifications=[_cert("ISO 27001")]),
        ],
        certificaciones=[{"nombre": "ISO 27001"}],
    )

    sap = alcance.tecnologias[0]
    assert {lic.id_externo: lic.estado for lic in sap.licitaciones} == {
        "CUMPLE": "cumple",
        "FALTA": "falta",
        "SIN-LEER": "sin_leer",
        "MARCO": "falta",
    }
    # Con dos tecnologías, una sola ventana.
    assert alcance.tecnologias[1].licitaciones == []
    assert (alcance.total, alcance.cumple, alcance.sin_leer) == (4, 1, 1)
    # Estar en un marco no se compra con un certificado.
    assert [(o.nombre, o.abre) for o in alcance.opciones] == [("ENS, categoría alta", 1)]


def test_y_si_tuvieras_cuenta_lo_que_abre_cada_cosa_sola():
    economica = {"economic_solvency": [_volumen(1_234_567)]}
    alcance = _alcance(
        [
            _pliego("A", certifications=[_cert("ENS nivel medio")]),
            _pliego("B", certifications=[_cert("ENS categoría ALTA")], **economica),
            _pliego("C", **economica),
        ],
        certificaciones=[{"nombre": "ISO 9001"}],
        facturacion=[{"ejercicio": 2025, "importe_eur": 900_000}],
    )

    assert {o.nombre: (o.abre, o.piden) for o in alcance.opciones} == {
        "ENS, categoría alta": (1, 2),
        "ENS, categoría media": (1, 1),
        "1.300.000 € de facturación en un año": (1, 2),
    }
    b = next(lic for lic in alcance.tecnologias[0].licitaciones if lic.id_externo == "B")
    assert [falta.con for falta in b.faltan] == [["cert:ens, categoria alta"], ["facturacion"]]


def test_lo_no_declarado_frena_y_lo_que_hay_que_mirar_a_mano_no():
    pliegos = [
        _pliego(
            "A",
            economic_solvency=[_volumen(500_000)],
            technical_solvency=[hecho("Haber trabajado para la Administración")],
        )
    ]
    sin_declarar = _alcance(pliegos, certificaciones=[{"nombre": "ISO 9001"}])
    lic = sin_declarar.tecnologias[0].licitaciones[0]
    assert (lic.estado, lic.por_comprobar) == ("falta", 1)
    assert [f.con for f in lic.faltan] == [["facturacion"]]

    declarada = _alcance(pliegos, facturacion=[{"ejercicio": 2025, "importe_eur": 600_000}])
    assert declarada.tecnologias[0].licitaciones[0].estado == "cumple"
    assert _alcance(pliegos).declarada is False


def test_si_no_se_ha_podido_comprobar_nada_no_se_dice_que_cumples():
    a_mano = _pliego("A", technical_solvency=[hecho("Haber trabajado para la Administración")])
    alcance = _alcance([a_mano], certificaciones=[{"nombre": "ISO 9001"}])

    (lic,) = alcance.tecnologias[0].licitaciones
    assert (lic.estado, lic.por_comprobar, lic.faltan) == ("por_comprobar", 1, [])
    assert (alcance.cumple, alcance.por_comprobar) == (0, 1)


def test_un_seguro_no_se_mide_ni_se_abre_con_la_facturacion():
    alcance = _alcance(
        [
            _pliego(
                "A",
                economic_solvency=[
                    hecho("Seguro de responsabilidad civil", amount_eur=3_000_000),
                    _volumen(500_000),
                ],
            )
        ],
        facturacion=[{"ejercicio": 2025, "importe_eur": 100_000}],
    )

    (opcion,) = alcance.opciones
    assert (opcion.nombre, opcion.abre) == ("500.000 € de facturación en un año", 1)
    (lic,) = alcance.tecnologias[0].licitaciones
    assert ([f.requisito for f in lic.faltan], lic.por_comprobar) == (["Volumen anual"], 1)


def test_con_la_mitad_de_lo_pedido_falta_la_otra_mitad():
    largo = (
        "Certificado del sistema de gestión de la calidad conforme a la norma UNE-EN ISO "
        "9001:2015 en vigor, expedido por entidad acreditada por ENAC, e ISO 14001"
    )
    alcance = _alcance(
        [_pliego(pide, certifications=[_cert(pide)]) for pide in ("ISO 9001 y 14001", largo)],
        certificaciones=[{"nombre": "UNE-EN ISO 9001:2015"}],
    )

    assert [lic.estado for lic in alcance.tecnologias[0].licitaciones] == ["falta", "falta"]
    assert {o.nombre: o.abre for o in alcance.opciones} == {"ISO 9001 e ISO 14001": 2}


def test_lo_que_no_tiene_cita_no_frena_por_declarar_otra_cosa():
    sin_cita = {**_cert("ISO 14001"), "evidence": []}
    alcance = _alcance([_pliego("A", certifications=[_cert("ISO 9001"), sin_cita])])

    (lic,) = alcance.tecnologias[0].licitaciones
    assert ([f.requisito for f in lic.faltan], lic.por_comprobar) == (["ISO 9001"], 1)
    assert {o.nombre: o.abre for o in alcance.opciones} == {"ISO 9001": 1}


@pytest.mark.parametrize(
    ("requisito", "vale"),
    [
        ("Pólizas de responsabilidad civil por 300.000 €", False),
        ("Cobertura de RC profesional de 300.000 €", False),
        ("Capital social mínimo de 300.000 €", False),
        ("Póliza de RC de 300.000 €, con copia de la factura de la prima", False),
        ("Seguro de 300.000 € con independencia del volumen de negocio", False),
        ("Ingresos anuales de 300.000 € o patrimonio neto de 200.000 €", True),
        ("Cifra neta anual de negocios de 300.000 € o seguro de RC", True),
        ("Patrimonio neto positivo y cifra de negocios superior a 375.495 €", True),
    ],
)
def test_la_cifra_es_de_quien_la_lleva_detras(requisito: str, vale: bool):
    assert no_es_volumen(requisito) is not vale


def test_el_que_pide_mas_de_lo_que_se_propone_tambien_frena():
    """La cifra propuesta es la mediana: el pliego de 10 M€ no sale como que se cumple."""
    tecnica = {"technical_solvency": [hecho("Contratos de SAP")]}
    alcance = _alcance(
        [
            _pliego(lic, economic_solvency=[_volumen(pide)], **tecnica)
            for lic, pide in (("A", 500_000), ("B", 1_000_000), ("C", 10_000_000))
        ],
        referencias=[{"organo": "AEAT", "tecnologia": "SAP", "anio": 2025}],
    )

    assert [(lic.estado, lic.faltan[0].con) for lic in alcance.tecnologias[0].licitaciones] == [
        ("falta", ["facturacion"]),
        ("falta", ["facturacion"]),
        ("falta", []),
    ]
    assert (alcance.cumple, alcance.opciones[0].abre) == (0, 2)


def test_una_clasificacion_empresarial_se_propone_como_lo_que_es():
    solvencia = [
        RequisitoSolvenciaOficial(orden=1, clase="economica", umbral_importe=500_000),
        RequisitoSolvenciaOficial(orden=2, clase="clasificacion", tipo_codigo="V23"),
    ]
    clasificacion = "Clasificación Grupo V, Subgrupo 2, Categoría 3"
    pliego = _Pliego(
        "A",
        ficha({"certifications": [_cert(clasificacion)]}),
        CondicionesOficiales(
            licitacion_id="A",
            url_publicacion="https://contrataciondelestado.es/A",
            actualizado="2026-10-12T10:00:00Z",
            ambitos=[CondicionesAmbito(solvencia=solvencia)],
        ),
        CIERRA,
    )
    alcance = _alcance([pliego], facturacion=[{"ejercicio": 2025, "importe_eur": 100_000}])

    # Quien está clasificado no tiene que acreditar además el volumen.
    assert {o.nombre: o.abre for o in alcance.opciones}[clasificacion] == 1


@pytest.mark.parametrize(
    "raro",
    [
        {"team_requirements": [hecho("Agentes", role="Agente", quantity=10_000)]},
        {"team_requirements": [hecho("Agentes", role="Agente", quantity=10**400)]},
        {"team_requirements": [hecho("Perfil", role="  ", quantity=2)]},
        {"team_requirements": [hecho("Perfil", role="Jefe\x00", quantity=2)]},
        {"certifications": [hecho("Certificado", name="  ", scope="company")]},
        {
            "certifications": [
                hecho("Clasificación", name="Grupo V, Subgrupo 2, Categoría 3", scope="team")
            ]
        },
        {"economic_solvency": [hecho(f"Volumen anual de {'9' * 400} euros")]},
        {"economic_solvency": [hecho("Volumen anual", amount_eur=float("inf"))]},
    ],
)
def test_un_dato_raro_de_un_pliego_no_deja_sin_alcance(raro: dict[str, Any]):
    alcance = _alcance(
        [_pliego("RARO", **raro), _pliego("ISO", certifications=[_cert("ISO 9001")])]
    )

    assert alcance.total == 2
    assert {o.nombre: o.abre for o in alcance.opciones}["ISO 9001"] == 1


def test_el_alcance_no_repite_trabajo_con_un_perfil_lleno(monkeypatch: pytest.MonkeyPatch):
    """Cada texto se pliega una vez, y cada propuesta mira solo lo que puede cambiar."""
    from services import go_no_go
    from shared import normalization

    plegados: list[str] = []
    equipos: list[int] = []
    sin_tildes, evaluar_equipo = normalization.sin_tildes, go_no_go._evaluar_equipo
    monkeypatch.setattr(
        normalization, "sin_tildes", lambda texto: plegados.append(texto) or sin_tildes(texto)
    )
    monkeypatch.setattr(
        go_no_go, "_evaluar_equipo", lambda *a: equipos.append(1) or evaluar_equipo(*a)
    )
    pliegos = [
        _pliego(
            f"L{i}",
            certifications=[_cert(f"Certificado de fabricante {i}-{j}") for j in range(3)],
            team_requirements=[hecho(f"Perfil {j}", role=f"Consultor {i}-{j}") for j in range(3)],
        )
        for i in range(5)
    ]
    ofertas = [
        {
            "pursuit_id": i,
            "licitacion_id": f"L{i % 5}",
            "titulo": "Oferta",
            "organo": None,
            "tender_deadline": "2026-11-10",
            "status": "preparing",
        }
        for i in range(20)
    ]

    _alcance(
        pliegos,
        ofertas=ofertas,
        certificaciones=[
            {"nombre": f"Propio {j}", "vigente_hasta": "2026-10-20"} for j in range(50)
        ],
        perfiles_equipo=[{"rol": f"Rol {j}", "anios": 1, "cantidad": 1} for j in range(50)],
    )

    # 130 textos distintos entre los pliegos y el perfil, más las propuestas.
    assert len(plegados) < 400
    # Una vez cada pliego, más una por cada perfil que se le propone.
    assert len(equipos) == 5 + 15


def test_de_un_texto_largo_no_se_guarda_nada(monkeypatch: pytest.MonkeyPatch):
    from services import normas

    leidos: list[str] = []
    leer = normas._recordar(lambda texto: leidos.append(texto) or len(texto))
    for texto in ("ISO 9001", "x" * 5_000):
        assert (leer(texto), leer(texto)) == (len(texto), len(texto))
    assert [len(texto) for texto in leidos] == [8, 5_000, 5_000]


def test_un_papel_ya_renovado_no_avisa():
    oferta = {
        "pursuit_id": 1,
        "licitacion_id": "A",
        "titulo": "A",
        "organo": "Gobierno de Navarra",
        "tender_deadline": "2026-11-10",
        "status": "preparing",
    }
    anterior = {"nombre": "Hacienda", "tipo": "corriente_aeat", "vigente_hasta": "2026-10-23"}
    renovado = {**anterior, "nombre": "Hacienda, octubre", "vigente_hasta": "2027-04-20"}

    assert _alcance([], ofertas=[oferta], certificaciones=[anterior]).papeles
    assert _alcance([], ofertas=[oferta], certificaciones=[anterior, renovado]).papeles == []


def test_avisa_del_papel_que_caduca_antes_de_cerrar_una_oferta():
    def oferta(pid: int, lic: str, cierra: str, status: str = "preparing") -> dict[str, Any]:
        return {
            "pursuit_id": pid,
            "licitacion_id": lic,
            "titulo": lic,
            "organo": "Gobierno de Navarra",
            "tender_deadline": cierra,
            "status": status,
        }

    alcance = _alcance(
        [_pliego("PIDE-ISO", certifications=[_cert("ISO 9001")])],
        ofertas=[
            oferta(1, "PIDE-ISO", "2026-11-10"),
            oferta(2, "OTRA", "2026-11-05"),
            oferta(3, "PRESENTADA", "2026-11-01", "submitted"),
        ],
        certificaciones=[
            {"nombre": "Hacienda", "tipo": "corriente_aeat", "vigente_hasta": "2026-10-23"},
            {"nombre": "ISO 9001", "vigente_hasta": "2026-10-30"},
            {"nombre": "ISO 14001", "vigente_hasta": "2026-10-30"},
        ],
    )

    # El papeleo lo piden todas: la primera que cierra. La ISO, solo quien la nombra.
    assert {p.nombre: p.pursuit_id for p in alcance.papeles} == {"Hacienda": 2, "ISO 9001": 1}
