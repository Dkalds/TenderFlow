"""Las palabras que «Mi perfil» sugiere y los escalones de importe que propone.

shortcut: lista a mano, sacarla de los títulos publicados cuando se quede corta.
"""

from __future__ import annotations

from typing import Final

#: Productos y fabricantes: dicen por sí solos de qué va el contrato.
PRODUCTOS: Final[tuple[str, ...]] = (
    *(
        "SAP",
        "SuccessFactors",
        "Ariba",
        "Salesforce",
        "MuleSoft",
        "Tableau",
        "Oracle",
        "PeopleSoft",
    ),
    *("Microsoft 365", "Dynamics 365", "Power BI", "Power Platform", "SharePoint", "Azure", "AWS"),
    *("Google Workspace", "ServiceNow", "Odoo", "Meta4", "Workday", "Qlik", "MicroStrategy", "SAS"),
    *("VMware", "Citrix", "Red Hat", "Cisco", "Fortinet", "Palo Alto", "Veeam", "NetApp", "Splunk"),
    *("ArcGIS", "AutoCAD", "Liferay", "Drupal", "WordPress", "Moodle", "Jira", "Adobe", "Genesys"),
    *("Java", ".NET", "Python", "Kubernetes", "ERP", "CRM", "BIM"),
)

#: En qué consiste el trabajo o el suministro. Más amplias: varias salen a cientos.
TRABAJOS: Final[tuple[str, ...]] = (
    *("implantación", "consultoría", "migración", "mantenimiento", "desarrollo", "integración"),
    *("soporte", "analítica", "formación", "auditoría", "licencias", "suscripción", "suministro"),
    *("oficina técnica", "ciberseguridad", "inteligencia artificial", "digitalización", "nube"),
    *("administración electrónica", "sede electrónica", "gestión documental", "interoperabilidad"),
    *("copias de seguridad", "centro de datos", "servidores", "almacenamiento", "redes", "wifi"),
    *("telefonía", "comunicaciones", "fibra óptica", "hardware", "equipos informáticos"),
    *("ordenadores", "portátiles", "tableta", "impresoras", "videovigilancia", "audiovisual"),
    *("control de accesos", "página web", "portal web", "aplicación móvil", "accesibilidad"),
    *("recursos humanos", "nómina", "contabilidad", "recaudación", "padrón", "cita previa"),
    *("historia clínica", "cartografía", "atención a usuarios", "alojamiento", "arrendamiento"),
)

VOCABULARIO: Final[tuple[str, ...]] = (*PRODUCTOS, *TRABAJOS)

#: Los importes en que se para el rango de «Mi perfil». El primero y el último son
#: «sin mínimo» y «sin máximo».
PASOS_IMPORTE: Final[tuple[float, ...]] = tuple(
    float(paso)
    for paso in (
        *(1_000, 2_000, 5_000, 10_000, 20_000, 30_000, 40_000, 50_000, 75_000),
        *(100_000, 150_000, 200_000, 300_000, 500_000, 750_000),
        *(1_000_000, 1_500_000, 2_000_000, 3_000_000, 4_000_000, 5_000_000, 7_500_000),
        *(10_000_000, 15_000_000, 20_000_000, 30_000_000, 50_000_000, 100_000_000),
    )
)


def paso_por_encima(importe: float) -> float | None:
    """El primer escalón en el que cabe; ``None`` si pide quitar el máximo."""
    return next((paso for paso in PASOS_IMPORTE[:-1] if paso >= importe), None)


def paso_por_debajo(importe: float) -> float | None:
    """El último escalón que no lo deja fuera; ``None`` si pide quitar el mínimo."""
    return next((paso for paso in reversed(PASOS_IMPORTE[1:]) if paso <= importe), None)
