"""Los ajustes de la organización se leen aunque el blob lleve claves ajenas al modelo.

``OrganizationSettings`` es ``extra="forbid"``: validar el blob entero tiraba toda la
configuración y el valor ponderado volvía a los defaults.
"""

from unittest.mock import patch

from services import direccion


def test_direccion_conserva_las_probabilidades_propias() -> None:
    blob = {
        "probabilidades_etapa": {"identified": 50},
        "alerta_por_defecto": {"reglas": [1], "user_id": 7},
    }
    with patch.object(direccion.OrganizationRepository, "get_settings", return_value=blob):
        assert direccion._ajustes(1).probabilidades_etapa["identified"] == 50
