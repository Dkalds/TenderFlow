"""Escena de demostración para las capturas de la portada.

Completa la base que deja ``scripts/seed_dev.py --with-predicciones`` para que
el Radar se vea como lo ve quien ya lo usa: un perfil declarado, adjudicaciones
con las que medir la competencia, evidencia de tecnología y un mercado abierto
de más de 50 importes, que es desde donde el importe se compara con él y no con
todo el histórico.

Va aparte del seed común porque los E2E cuentan sus filas (12 abiertas y 3
adjudicadas). Por lo mismo, se siembra en una base propia y no en la de los E2E.

Uso (idempotente; las órdenes completas, en ``web/e2e/capturas-landing.spec.ts``):
    python scripts/seed_dev.py --with-predicciones
    python scripts/seed_capturas.py

Todo lo que inserta es inventado: ``fuente='seed'`` y prefijo ``SEED-``, así que
``seed_dev.py --reset`` borra los expedientes; el perfil de la cuenta de
demostración se queda.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.seed_dev import _SAMPLE_LICITACIONES, _build_licitacion, _dia  # noqa: E402

CUENTA = "demo@tenderflow.dev"

#: Una consultora de ERP. Con los CPV exactos de los expedientes de cabeza la
#: afinidad sale igual con embeddings que sin ellos. Sin pesos propios: manda el
#: reparto por defecto, que es el que dibuja la portada.
PERFIL: dict[str, Any] = {
    "afinidad_keywords": ["SAP", "S/4HANA", "ERP", "gestión económica", "nóminas"],
    "cpvs": ["72263000", "72267000"],
}

#: Los que encabezan la bandeja: título, órgano, CCAA, provincia, importe, CPV,
#: tecnología, días de plazo, fuerza de la señal técnica y baja esperada.
_DESTACADAS = [
    (
        "Mantenimiento y evolución de SAP S/4HANA para la gestión económica",
        ("Junta de Castilla y León", "Castilla y León", "Valladolid"),
        (470_000.0, "72267000", "SAP", 24, 0.96, 0.09),
    ),
    (
        "Implantación de SAP SuccessFactors para nóminas y personal",
        ("Gobierno de Navarra", "Navarra", "Navarra"),
        (600_000.0, "72263000", "SAP", 31, 0.93, 0.16),
    ),
    (
        "Evolución de Salesforce para la atención a la ciudadanía",
        ("Diputación de Valencia", "Comunitat Valenciana", "Valencia"),
        (780_000.0, "72212000", "SALESFORCE", 28, 0.9, 0.08),
    ),
    (
        "Oficina técnica de Microsoft Azure y Dynamics 365",
        ("Universidad de Zaragoza", "Aragón", "Zaragoza"),
        (690_000.0, "72220000", "MICROSOFT", 19, 0.8, 0.21),
    ),
]

#: El resto del mercado abierto: contratos pequeños de TI que no son lo que
#: vende la cuenta. Solo importan por su número y su importe.
_MERCADO = [
    ("Soporte a usuarios y gestión de incidencias", "72611000", "PUESTO_TRABAJO"),
    ("Renovación de licencias de ofimática", "48310000", "PUESTO_TRABAJO"),
    ("Mantenimiento de la red corporativa y del cableado", "32412000", "CLOUD_INFRA"),
    ("Alojamiento y mantenimiento del portal web", "72415000", "DESARROLLO"),
    ("Suministro de ordenadores portátiles", "30213100", "PUESTO_TRABAJO"),
    ("Digitalización de expedientes en papel", "79999100", "GESTION_DOCUMENTAL"),
    ("Servicio de copias de seguridad en la nube", "72317000", "CLOUD_INFRA"),
]
_ORGANOS = [
    ("Ayuntamiento de Gijón", "Asturias", "Asturias"),
    ("Cabildo de Tenerife", "Canarias", "Santa Cruz de Tenerife"),
    ("Universidad de Murcia", "Región de Murcia", "Murcia"),
    ("Diputación de Badajoz", "Extremadura", "Badajoz"),
    ("Gobierno de Cantabria", "Cantabria", "Cantabria"),
    ("Ayuntamiento de Logroño", "La Rioja", "La Rioja"),
]

#: Ofertas que recibió cada adjudicación comparable, por CPV. Con tres o más por
#: CPV-4 la competencia sale de su propio segmento.
_COMPARABLES: dict[str, tuple[str, tuple[int, ...]]] = {
    "72267000": ("Mantenimiento del sistema de gestión económica", (2, 3, 2, 3, 2)),
    "72212000": ("Desarrollo de la plataforma de tramitación", (5, 4, 6, 5)),
    "72220000": ("Oficina técnica de transformación digital", (4, 5, 4)),
    "48310000": ("Licencias de ofimática", (6, 5, 7)),
    "72611000": ("Centro de atención a usuarios", (8, 9, 8)),
    "32412000": ("Mantenimiento de la red de comunicaciones", (6, 7, 5)),
}
_ADJUDICATARIAS = ["Consultora Demo Norte S.L.", "Sistemas Demo Sur S.A.", "Demo Integra S.L."]


def abiertas() -> list[dict[str, Any]]:
    """Los expedientes abiertos que añade la escena, con su baja esperada en ``p50``."""
    filas = []
    for i, (titulo, organo, datos) in enumerate(_DESTACADAS):
        importe, cpv, tecnologia, plazo, senal, p50 = datos
        filas.append((101 + i, titulo, organo, importe, cpv, tecnologia, plazo, senal, p50))
    for i in range(len(_MERCADO) * len(_ORGANOS)):
        titulo, cpv, tecnologia = _MERCADO[i % len(_MERCADO)]
        organo = _ORGANOS[i // len(_MERCADO)]
        importe = 42_000.0 + 7_000.0 * (i * 11 % 23)
        filas.append((201 + i, titulo, organo, importe, cpv, tecnologia, 9 + i, 0.45, 0.28))
    return [
        {
            "id_externo": f"SEED-2026-{numero}",
            "titulo": titulo,
            "descripcion": f"{titulo}. Expediente de demostración.",
            "organo_contratacion": organo[0],
            "ccaa": organo[1],
            "provincia": organo[2],
            "importe": importe,
            "cpv": cpv,
            "tipo_contrato": "Servicios",
            # `ADM`, el del seed común, no tiene nombre en la web y saldría el código.
            "estado": "PUB",
            "fecha_publicacion": _dia(plazo - 60),
            "fecha_limite": _dia(plazo),
            "tecnologia": tecnologia,
            "ml_proba": senal,
            "p50": p50,
        }
        for numero, titulo, organo, importe, cpv, tecnologia, plazo, senal, p50 in filas
    ]


def comparables() -> list[tuple[dict[str, Any], int, str]]:
    """``(expediente adjudicado, ofertas recibidas, adjudicataria)`` del último año."""
    filas: list[tuple[dict[str, Any], int, str]] = []
    for cpv, (titulo, ofertas) in _COMPARABLES.items():
        for n in ofertas:
            i = len(filas)
            organo, ccaa, provincia = _ORGANOS[i % len(_ORGANOS)]
            expediente = {
                "id_externo": f"SEED-2025-{101 + i}",
                "titulo": titulo,
                "organo_contratacion": organo,
                "ccaa": ccaa,
                "provincia": provincia,
                "importe": 150_000.0 + 20_000.0 * i,
                "cpv": cpv,
                "tipo_contrato": "Servicios",
                "estado": "ADJ",
                "fecha_publicacion": _dia(-160 - 9 * i),
                "fecha_limite": _dia(-120 - 9 * i),
            }
            filas.append((expediente, n, _ADJUDICATARIAS[i % len(_ADJUDICATARIAS)]))
    return filas


def comprobar_base_local(entorno: str, dsn: str) -> None:
    """La escena guarda datos inventados: solo en el Postgres local de desarrollo."""
    from psycopg.conninfo import conninfo_to_dict

    from config.settings_bd import _LOCAL_DB_HOSTS

    # `hostaddr` manda sobre `host` al conectar, y los dos admiten una lista. libpq
    # también lo toma del entorno, y un `service` puede traer cualquier destino.
    partes = conninfo_to_dict(dsn)
    host = partes.get("host") or ""
    destinos = f"{host},{partes.get('hostaddr') or os.environ.get('PGHOSTADDR') or host}"
    if entorno != "dev" or partes.get("service") or not set(destinos.split(",")) <= _LOCAL_DB_HOSTS:
        raise SystemExit("La escena de las capturas solo se siembra con ENV=dev y una base local.")


def sembrar() -> int:
    """Escribe la escena y devuelve cuántos expedientes abiertos deja con señal."""
    from db.database import (
        Adjudicacion,
        now_utc_iso,
        replace_adjudicaciones_batch,
        upsert_licitaciones_with_history,
    )
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.tecnologia_pliego import TechSignal, TecnologiaPliegoRepository
    from db.repositories.user_profiles import upsert_user_profile
    from db.semillas import upsert_predicciones_demo
    from db.users import get_user_by_email

    cuenta = get_user_by_email(CUENTA)
    if cuenta is None:
        raise SystemExit("Falta la cuenta de demostración: siembra antes con scripts/seed_dev.py.")

    nuevas, historico = abiertas(), comparables()
    upsert_licitaciones_with_history(
        [_build_licitacion(d) for d in [*nuevas, *(d for d, _, _ in historico)]], "seed"
    )
    replace_adjudicaciones_batch(
        {
            d["id_externo"]: [
                Adjudicacion(
                    licitacion_id=d["id_externo"],
                    nombre=adjudicataria,
                    importe_adjudicado=round(d["importe"] * 0.87, 2),
                    fecha_adjudicacion=_dia(-60 - 9 * i),
                    n_ofertas_recibidas=ofertas,
                )
            ]
            for i, (d, ofertas, adjudicataria) in enumerate(historico)
        }
    )
    ahora = now_utc_iso()
    upsert_predicciones_demo(
        [(d["id_externo"], d["p50"] * 0.5, d["p50"], d["p50"] * 1.6, 0, ahora) for d in nuevas]
    )

    # También las del seed común: sin evidencia, sus filas llevan su propio aviso.
    con_senal = [*nuevas, *(d for d in _SAMPLE_LICITACIONES if d["estado"] == "ADM")]
    senales = TecnologiaPliegoRepository()
    for d in con_senal:
        tecnologia = str(d["tecnologia"])
        senales.upsert_signals(
            d["id_externo"],
            method="keywords",
            signal_version="demo",
            scores={tecnologia: TechSignal(score=float(d["ml_proba"]), matched_terms=[tecnologia])},
        )

    usuario = int(cuenta["id"])
    organizacion = OrganizationRepository().ensure_personal_organization(usuario)
    upsert_user_profile(PERFIL, int(organizacion["id"]), user_id=usuario)
    return len(con_senal)


if __name__ == "__main__":
    from config import settings

    comprobar_base_local(settings.ENV, settings.DATABASE_URL.get_secret_value())
    print(f"[capturas] Escena lista: {sembrar()} expedientes abiertos con señal.")
