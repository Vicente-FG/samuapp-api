"""Pruebas unitarias del motor de reglas de despacho (RN-01..RN-11)."""

from __future__ import annotations

import pytest

from core.contracts import Involucrado, NivelAlerta, Siniestro
from core.rules.dispatch_rules import (
    _ambulancias_por_riesgo,
    estimar_riesgo_degradado,
    puntaje_degradado,
    recomendacion_degradada,
    recomendacion_modelo,
)


def _siniestro(
    hora: int = 12,
    urbano: bool = True,
    tipos: tuple[str, ...] = ("Auto",),
    edades: tuple[int, ...] = (35,),
) -> Siniestro:
    """Construye un siniestro de pruebas con los involucrados indicados."""
    involucrados = [
        Involucrado(sexo="M", edad=edad, tipo=tipo)
        for tipo, edad in zip(tipos, edades, strict=True)
    ]
    return Siniestro(
        fecha="2026-11-20",
        hora=hora,
        comuna="Colchane",
        region="Tarapacá",
        urbano=urbano,
        involucrados=involucrados,
    )


# --- modo degradado ---------------------------------------------------------


def test_modo_degradado_umbral_de_alerta_hospitalaria() -> None:
    """Puntaje >= 5: alerta hospitalaria, con una ambulancia por involvedor."""
    siniestro = _siniestro(
        hora=3, urbano=False, tipos=("Camion", "Auto"), edades=(30, 40)
    )

    assert puntaje_degradado(siniestro) >= 5
    recomendacion = recomendacion_degradada(siniestro)

    # RN-11: con 2 involucrados se despachan 2 ambulancias, no 3.
    assert recomendacion.ambulancias == 2
    assert recomendacion.paramedico is True
    assert recomendacion.helicoptero is False
    assert recomendacion.alerta_hospital is True
    assert recomendacion.nivel_alerta is NivelAlerta.ALERTA_HOSPITAL
    assert recomendacion.fundamento.startswith(
        "Modo degradado: heurística por geografía, franja horaria y tipo de vehículo."
    )
    assert "Se despachan 2 ambulancias para 2 involucrados." in recomendacion.fundamento


def test_modo_degradado_umbral_de_despacho_reforzado() -> None:
    """Puntaje >= 3: despacho reforzado."""
    siniestro = _siniestro(hora=3, urbano=True, tipos=("Auto",), edades=(80,))

    assert puntaje_degradado(siniestro) == 3
    recomendacion = recomendacion_degradada(siniestro)

    assert recomendacion.ambulancias == 1
    assert recomendacion.paramedico is True
    assert recomendacion.helicoptero is False
    assert recomendacion.alerta_hospital is False
    assert recomendacion.nivel_alerta is NivelAlerta.REFORZADO
    assert recomendacion.fundamento.startswith(
        "Modo degradado: heurística con puntaje de riesgo intermedio."
    )


def test_modo_degradado_sin_factores_de_riesgo() -> None:
    """Puntaje bajo: una ambulancia y despacho estándar."""
    siniestro = _siniestro(hora=12, urbano=True, tipos=("Auto",), edades=(35,))

    assert puntaje_degradado(siniestro) == 0
    recomendacion = recomendacion_degradada(siniestro)

    assert recomendacion.ambulancias == 1
    assert recomendacion.paramedico is False
    assert recomendacion.helicoptero is False
    assert recomendacion.alerta_hospital is False
    assert recomendacion.nivel_alerta is NivelAlerta.ESTANDAR
    assert recomendacion.fundamento.startswith(
        "Modo degradado: sin factores de riesgo identificados."
    )


def test_modo_degradado_un_involucrado_no_recibe_tres_ambulancias() -> None:
    """RN-11: un solo involvedor nunca recibe más de una ambulancia."""
    siniestro = _siniestro(hora=3, urbano=False, tipos=("Camion",), edades=(80,))

    assert puntaje_degradado(siniestro) >= 5
    recomendacion = recomendacion_degradada(siniestro)

    assert recomendacion.ambulancias == 1
    assert recomendacion.alerta_hospital is True
    assert recomendacion.nivel_alerta is NivelAlerta.ALERTA_HOSPITAL


def test_modo_degradado_umbral_de_veinticuatro_horas() -> None:
    """El rango de evening (18-21) aporta un punto al puntaje."""
    diurna = _siniestro(hora=12, urbano=True, tipos=("Auto",), edades=(35,))
    vespertina = _siniestro(hora=19, urbano=True, tipos=("Auto",), edades=(35,))

    assert puntaje_degradado(diurna) == 0
    assert puntaje_degradado(vespertina) == 1
    assert recomendacion_degradada(vespertina).ambulancias == 1


def test_heuristica_degradada_es_conservadora() -> None:
    """La heurística de riesgo no supera los topes y crece con el puntaje."""
    escenario_bajo = _siniestro(hora=12, urbano=True, tipos=("Auto",), edades=(35,))
    escenario_alto = _siniestro(
        hora=3, urbano=False, tipos=("Camion", "Bus"), edades=(80, 30)
    )

    p_bajo, vg_bajo = estimar_riesgo_degradado(escenario_bajo)
    p_alto, vg_alto = estimar_riesgo_degradado(escenario_alto)

    assert 0.0 < p_bajo < p_alto <= 0.60
    assert 0.0 < vg_bajo < vg_alto <= 3.0


# --- recomendacion del modelo ----------------------------------------------


def test_recomendacion_del_modelo_reproduce_el_ejemplo_del_contrato() -> None:
    """P(fatal) 41,2 % y VG 2,08 con 3 involucrados reproducen §4.9."""
    recomendacion = recomendacion_modelo(0.412, 2.08, 3)

    assert recomendacion.ambulancias == 3
    assert recomendacion.paramedico is True
    assert recomendacion.helicoptero is False
    assert recomendacion.alerta_hospital is True
    assert recomendacion.nivel_alerta is NivelAlerta.ALERTA_HOSPITAL
    assert recomendacion.fundamento == (
        "P(fatal) 41,2 % (30–60 %) y 2,1 víctimas graves estimadas (1,0–3,0). "
        "Se despachan 3 ambulancias para 3 involucrados."
    )


def test_rn08_el_minimo_de_ambulancias_es_uno() -> None:
    """RN-08: el mínimo de ambulancias es siempre 1."""
    recomendacion = recomendacion_modelo(0.01, 0.0, 1)

    assert recomendacion.ambulancias == 1
    assert recomendacion.nivel_alerta is NivelAlerta.ESTANDAR
    assert recomendacion.paramedico is False


def test_rn01_ambulancias_segun_victimas_graves() -> None:
    """RN-01 con 4 involucrados: una ambulancia por persona."""
    recomendacion = recomendacion_modelo(0.65, 4.0, 4)

    assert recomendacion.ambulancias == 4
    assert recomendacion.helicoptero is True
    assert recomendacion.nivel_alerta is NivelAlerta.ALERTA_HOSPITAL


def test_banda_reforzada_por_probabilidad_de_fatalidad() -> None:
    """Una fatalidad entre 10 % y 30 % exige despacho reforzado."""
    recomendacion = recomendacion_modelo(0.20, 0.5, 1)

    assert recomendacion.nivel_alerta is NivelAlerta.REFORZADO
    assert recomendacion.paramedico is True
    assert recomendacion.ambulancias == 1


def test_alerta_hospitalaria_por_victimas_graves() -> None:
    """RN-03: con más de 0,5 victimas graves se alerta al hospital."""
    recomendacion = recomendacion_modelo(0.35, 1.2, 2)

    assert recomendacion.alerta_hospital is True
    assert recomendacion.nivel_alerta is NivelAlerta.ALERTA_HOSPITAL
    assert recomendacion.ambulancias == 2


# --- RN-11: dimensionamiento por involucradas y riesgo ----------------------


def test_rn11_un_involucrado_no_recibe_tres_ambulancias() -> None:
    """RN-11: un involvedor con alta probabilidad de fatalidad recibe 1 ambulancia."""
    # Caso real medido con el modelo publicado: moto, 25 anos, comuna urbana.
    recomendacion = recomendacion_modelo(0.5646, 0.41, 1)

    assert recomendacion.ambulancias == 1
    assert recomendacion.paramedico is True
    assert recomendacion.alerta_hospital is True
    assert recomendacion.nivel_alerta is NivelAlerta.ALERTA_HOSPITAL
    assert recomendacion.helicoptero is False
    assert "Se despacha 1 ambulancia para 1 involucrado." in recomendacion.fundamento


def test_rn11_el_tope_recorta_un_dimensionamiento_imposible() -> None:
    """RN-11: no se despachan más ambulancias que personas involucradas."""
    recomendacion = recomendacion_modelo(0.65, 4.0, 2)

    assert recomendacion.ambulancias == 2
    assert "El tope de RN-11" in recomendacion.fundamento


@pytest.mark.parametrize(
    ("n_involucrados", "esperado"),
    [(2, 1), (3, 2), (4, 2), (5, 3), (6, 3), (9, 5), (10, 5)],
)
def test_rn11_riesgo_bajo_despacha_la_mitad(
    n_involucrados: int, esperado: int
) -> None:
    """Riesgo bajo (banda 0): la mitad de los involucrados, impares N+1."""
    recomendacion = recomendacion_modelo(0.05, 0.10, n_involucrados)

    assert recomendacion.nivel_alerta is NivelAlerta.ESTANDAR
    assert recomendacion.ambulancias == esperado


@pytest.mark.parametrize("n_involucrados", [1, 2, 3, 5, 10])
def test_rn11_riesgo_alto_despacha_una_por_involucrado(n_involucrados: int) -> None:
    """Riesgo mayor: una ambulancia por persona involucrada."""
    recomendacion = recomendacion_modelo(0.65, 0.50, n_involucrados)

    assert recomendacion.ambulancias == n_involucrados


def test_rn11_las_victimas_graves_cercanas_forzan_una_por_involucrado() -> None:
    """RN-11: si los involucrados se aproximan a las VG, una ambulancia cada uno."""
    ambulancias, mitigado = _ambulancias_por_riesgo(2, 0, 1.4)

    assert ambulancias == 2
    assert mitigado is False


def test_rn11_el_fundamento_explica_la_mitad_en_riesgo_bajo() -> None:
    """El fundamento deja constancia del criterio aplicado."""
    recomendacion = recomendacion_modelo(0.05, 0.10, 5)

    assert recomendacion.ambulancias == 3
    assert "Riesgo bajo: se despacha la mitad" in recomendacion.fundamento


def test_rn11_no_modifica_el_nivel_de_alerta() -> None:
    """RN-11 acota el recurso, no el nivel de alerta ni el paramédico."""
    con_uno = recomendacion_modelo(0.35, 1.2, 1)
    con_tres = recomendacion_modelo(0.35, 1.2, 3)

    assert con_uno.nivel_alerta is con_tres.nivel_alerta
    assert con_uno.paramedico is con_tres.paramedico
    assert con_uno.alerta_hospital is con_tres.alerta_hospital
    assert con_uno.ambulancias == 1
    assert con_tres.ambulancias == 3


# --- RN-07: helicopter ------------------------------------------------------


def test_rn07_el_helicoptero_exige_mas_de_un_involucrado() -> None:
    """Un helicóptero no se despacha para un accidentado único."""
    recomendacion = recomendacion_modelo(0.65, 4.0, 1)

    assert recomendacion.helicoptero is False


@pytest.mark.parametrize(
    ("p_fatal", "victimas"),
    [
        (0.65, 0.50),  # P(fatal) alta, pero sin victimas graves
        (0.20, 4.00),  # victimas graves altas, pero sin alta fatalidad
    ],
)
def test_rn07_el_helicoptero_exige_las_dos_condiciones(
    p_fatal: float, victimas: float
) -> None:
    """RN-07 exige P(fatal) > 60 % y VG > 3,0 a la vez."""
    recomendacion = recomendacion_modelo(p_fatal, victimas, 3)

    assert recomendacion.helicoptero is False


def test_rn07_el_helicoptero_se_mantiene_en_la_banda_maxima() -> None:
    """RN-07: con ambas condiciones y varios involucrados, el helicóptero sale."""
    recomendacion = recomendacion_modelo(0.65, 4.0, 4)

    assert recomendacion.helicoptero is True


# --- consistencia de la tabla de casos --------------------------------------


@pytest.mark.parametrize(
    ("p_fatal", "victimas", "n_involucrados", "esperado"),
    [
        (0.412, 2.08, 3, 3),
        (0.05, 0.10, 1, 1),
        (0.05, 0.10, 4, 2),
        (0.20, 0.50, 1, 1),
        (0.65, 4.00, 4, 4),
        (0.65, 4.00, 10, 10),
    ],
)
def test_ambulancias_son_consistentes(
    p_fatal: float, victimas: float, n_involucrados: int, esperado: int
) -> None:
    """El número de ambulancias es estable frente a los casos de la tabla."""
    assert (
        recomendacion_modelo(p_fatal, victimas, n_involucrados).ambulancias == esperado
    )
