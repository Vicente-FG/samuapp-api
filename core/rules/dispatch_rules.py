"""Motor de reglas de despacho: RN-01..RN-11 y modo degradado.

Reglas de negocio (documento de Etapa 3, §3.4):

* **RN-01** `ambulancias = max(1, floor(victimas_graves_pred * 1,5))`.
* **RN-02** `helicoptero = victimas_graves_pred > 1,0`.
* **RN-03** `alerta_hospital = victimas_graves_pred > 0,5`.
* **RN-04** `P(fatal) < 10 %` y `VG < 0,3` -> despacho estándar (1 ambulancia).
* **RN-05** `10-30 %` y `VG 0,3-1,0` -> despacho reforzado (1 ambulancia + paramédico).
* **RN-06** `30-60 %` y `VG 1,0-3,0` -> alerta hospitalaria, preparar equipo quirúrgico.
* **RN-07** `> 60 %` y `VG > 3,0` -> despachar helicoptero + multiple ambulancias.
* **RN-08** El mínimo de ambulancias es siempre 1.
* **RN-11** El número de ambulancias se acota a los involucrados registrados.

**RN-11: el dimensionamiento considera a los involucrados y el riesgo.** El
número de ambulancias no depende solo del pronóstico: depende de cuántas
personas participan en el siniestro y de la magnitud del riesgo. Se combinan
tres límites:

* **base RN-01**: `max(1, floor(VG * 1,5))`, el número de víctimas graves
  anticipadas.
* **dimensionamiento por riesgo**:
  * en **riesgo bajo** (banda 0: `P(fatal) < 10 %` y `VG < 0,3`) con varios
    involucrados se despacha **la mitad**: `ceil(n / 2)`, es decir, en los
    casos impares `N+1` (se redondea hacia arriba).
  * en **riesgo mayor** se despacha **una ambulancia por persona
    involucrada**, y lo mismo cuando **los involucrados se aproximan a las
    víctimas graves** (`VG >= 0,7 * n`).
* **techo**: a lo sumo `n` ambulancias, una por persona involucrada. No se
  puede evacuar a más personas de las que hay registradas.

El resultado es `min(max(base, dimensionamiento), techo)`, con el mínimo
absoluto de 1 (RN-08). Sin este acote, un siniestro de **un solo
involucrado** con alta probabilidad de fatalidad pero pocas víctimas graves
(por ejemplo, un camión pesado de madrugada en zona rural) recibía 3
ambulancias: el piso de la banda de riesgo se aplicaba sin mirar a los
involucrados. Con RN-11 ese caso queda en 1 ambulancia, con paramédico y
alerta hospitalaria si corresponde, que es lo que el despachador puede
ejecutar.

Los umbrales viven en constantes (`PACIENTES_POR_AMBULANCIA_RIESGO_BAJO` y
`FACTOR_VG_CERCANO`) para que el equipo pueda afinarlos con los datos
operativos del SAMU en una etapa posterior.

**Reconciliacion documentada de RN-02.** La tabla de reglas y el ejemplo del
contrato de la API se contradicen: RN-02 habilita el helicoptero con
`VG > 1,0`, mientras que el ejemplo contractual de `P(fatal) 41,2 %` y
`VG 2,08` declara `helicoptero: false`. Se adopta el criterio de RN-07, que
reserva el helicoptero para la banda máxima (`P(fatal) > 60 %` y `VG > 3,0`),
porque es el único que resulta coherente con el ejemplo publicado en §4.9 del
documento y con la SPA, que nunca envia helicoptero en la banda intermedia.
Queda anotado en el README para la revision del equipo.

La implementacion anterior resolvia el helicoptero con `banda >= 3`, donde la
banda efectiva es el maximo de las dos: eso es una semantica **OR** que
dispara el helicoptero con `P(fatal) > 60 %` aunque las victimas graves sean
casi cero. Se corrige a la conjuncion de RN-07 y se exige ademas **mas de un
involucrado**: un helicoptero para un accidentado unico no se justifica.

**Banda efectiva.** La banda de riesgo se calcula de forma independiente para
la probabilidad de fatalidad y para las victimas graves, y se toma la más
severa de las dos: ante unubinamiento, el despacho es conservador.
"""

from __future__ import annotations

import math

from core.contracts import DispatchRecommendation, NivelAlerta, Siniestro
from core.features.schema import EDAD_MAYOR_DEGRADADO
from core.features.taxonomy import TIPOS_PESADOS

__all__ = [
    "FACTOR_AMBULANCIAS",
    "PACIENTES_POR_AMBULANCIA",
    "PACIENTES_POR_AMBULANCIA_RIESGO_BAJO",
    "recomendacion_degradada",
    "recomendacion_modelo",
    "estimar_riesgo_degradado",
    "puntaje_degradado",
]

# --- RN-01, RN-08 ------------------------------------------------------------

#: Factor de ambulancias por victima grave estimada (RN-01).
FACTOR_AMBULANCIAS = 1.5

#: Mínimo absoluto de ambulancias en todo despacho (RN-08).
AMBULANCIAS_MINIMAS = 1

#: Pacientes por ambulancia en el despacho de riesgo alto: una ambulancia
#: por persona involucrada (cada persona viaja en su propia unidad).
PACIENTES_POR_AMBULANCIA = 1

#: Pacientes por ambulancia en el despacho de riesgo bajo: se despacha la
#: mitad de los involucrados, con redondeo hacia arriba (N+1 en los impares).
PACIENTES_POR_AMBULANCIA_RIESGO_BAJO = 2

#: Proporción de víctimas graves sobre los involucrados que se considera
#: "casi todos los involucrados están graves": obliga a una ambulancia por
#: persona involucrada aunque la banda de riesgo sea baja.
FACTOR_VG_CERCANO = 0.7

#: Ambulancias máximas por persona involucrada (RN-11): no se despacha más
#: de una ambulancia por cada persona registrada en el siniestro.
AMBULANCIAS_MAXIMAS_POR_INVOLUCRADO = 1

# --- RN-04, RN-05, RN-06, RN-07 ----------------------------------------------

#: Umbrales superior (excluido) de la banda de probabilidad de fatalidad.
UMBRAL_P_FATAL_ESTANDAR = 0.10
UMBRAL_P_FATAL_REFORZADO = 0.30
UMBRAL_P_FATAL_ALERTA = 0.60

#: Umbrales de la banda de victimas graves estimadas.
UMBRAL_VG_ESTANDAR = 0.3
UMBRAL_VG_REFORZADO = 1.0
UMBRAL_VG_ALERTA = 3.0

#: Umbral de victimas graves que activa la alerta hospitalaria (RN-03).
UMBRAL_ALERTA_HOSPITAL = 0.5

#: Etiqueta de cada banda de probabilidad de fatalidad.
ETIQUETAS_BANDA_P_FATAL: tuple[str, ...] = ("< 10 %", "10–30 %", "30–60 %", "> 60 %")

#: Etiqueta de cada banda de victimas graves.
ETIQUETAS_BANDA_VG: tuple[str, ...] = ("< 0,3", "0,3–1,0", "1,0–3,0", "> 3,0")

# --- Modo degradado ----------------------------------------------------------

#: Peso del ámbito rural en el puntaje degradado.
PESO_RURAL = 2
#: Peso de la franja horaria de madrugada (02:00 a 06:59).
PESO_HORARIO_MADRUGADA = 2
#: Peso de la franja horaria de evening (18:00 a 21:59).
PESO_HORARIO_EVENIDA = 1
#: Peso de la presencia de un vehículo pesado.
PESO_VEHICULO_PESADO = 2
#: Peso de la presencia de un involvedor de 75 anos o más.
PESO_ADULTO_MAYOR = 1

#: Rango horario de madrugada considerado en el puntaje degradado.
HORA_MADRUGADA_INICIO = 2
HORA_MADRUGADA_FIN = 6
#: Rango horario de evening considerado en el puntaje degradado.
HORA_EVENIDA_INICIO = 18
HORA_EVENIDA_FIN = 21

#: Puntaje a partir del cual el modo degradado exige alerta hospitalaria.
UMBRAL_ALERTA_HOSPITAL_DEGRADADO = 5
#: Puntaje a partir del cual el modo degradado exige despacho reforzado.
UMBRAL_REFORZADO_DEGRADADO = 3

# --- Heurística de riesgo del modo degradado --------------------------------

#: Probabilidad de fatalidad base de la heurística degradada.
P_FATAL_BASE_DEGRADADO = 0.03
#: Incremento de probabilidad de fatalidad por punto del puntaje degradado.
P_FATAL_POR_PUNTAJE = 0.055
#: Techo de la probabilidad de fatalidad en modo degradado.
P_FATAL_MAXIMO_DEGRADADO = 0.60
#: Victimas graves base de la heurística degradada.
VG_BASE_DEGRADADO = 0.15
#: Incremento de victimas graves por punto del puntaje degradado.
VG_POR_PUNTAJE = 0.32
#: Techo de victimas graves en modo degradado.
VG_MAXIMO_DEGRADADO = 3.0


def _formatear_decimal(valor: float, decimales: int = 1) -> str:
    """Formatea un número con coma decimal, como se usa en Chile."""
    return f"{valor:.{decimales}f}".replace(".", ",")


def _banda_p_fatal(p_fatal: float) -> int:
    """Banda de riesgo según la probabilidad de fatalidad (0 a 3)."""
    if p_fatal < UMBRAL_P_FATAL_ESTANDAR:
        return 0
    if p_fatal < UMBRAL_P_FATAL_REFORZADO:
        return 1
    if p_fatal < UMBRAL_P_FATAL_ALERTA:
        return 2
    return 3


def _banda_vg(victimas_graves: float) -> int:
    """Banda de riesgo según las victimas graves estimadas (0 a 3)."""
    if victimas_graves < UMBRAL_VG_ESTANDAR:
        return 0
    if victimas_graves < UMBRAL_VG_REFORZADO:
        return 1
    if victimas_graves <= UMBRAL_VG_ALERTA:
        return 2
    return 3


def _nivel_alerta(banda: int) -> NivelAlerta:
    """Nivel de alerta asociado a una banda de riesgo."""
    if banda == 0:
        return NivelAlerta.ESTANDAR
    if banda == 1:
        return NivelAlerta.REFORZADO
    return NivelAlerta.ALERTA_HOSPITAL


def _techo_ambulancias(n_involucrados: int) -> int:
    """Techo de ambulancias de RN-11: una por persona involucrada."""
    return max(
        AMBULANCIAS_MINIMAS,
        int(n_involucrados) * AMBULANCIAS_MAXIMAS_POR_INVOLUCRADO,
    )


def _ambulancias_por_riesgo(
    n_involucrados: int, banda: int, victimas_graves: float
) -> tuple[int, bool]:
    """Dimensionamiento por riesgo de RN-11.

    En **riesgo bajo** (banda 0) con varios involucrados se despacha la
    mitad, redondeando hacia arriba (N+1 en los impares). En riesgo mayor, o
    cuando los involucrados se aproximan a las víctimas graves, se despacha
    una ambulancia por persona involucrada.

    Devuelve el número de ambulancias y si se aplicó la mitigación de riesgo
    bajo.
    """
    n = max(1, int(n_involucrados))
    vg_cerca = victimas_graves >= n * FACTOR_VG_CERCANO
    if banda == 0 and not vg_cerca:
        mitigado = True
        return (
            max(
                AMBULANCIAS_MINIMAS,
                math.ceil(n / PACIENTES_POR_AMBULANCIA_RIESGO_BAJO),
            ),
            mitigado,
        )
    return n, False


def _dimensionar_ambulancias(
    base: int, n_involucrados: int, banda: int, victimas_graves: float
) -> tuple[int, bool, bool]:
    """Dimensiona las ambulancias combinando RN-01 y RN-11.

    Devuelve el número de ambulancias, si el techo de RN-11 recortó el
    dimensionamiento y si se aplicó la mitigación de riesgo bajo.
    """
    techo = _techo_ambulancias(n_involucrados)
    por_riesgo, mitigado = _ambulancias_por_riesgo(
        n_involucrados, banda, victimas_graves
    )
    dimensionado = max(base, por_riesgo)
    ambulancias = max(AMBULANCIAS_MINIMAS, min(dimensionado, techo))
    return ambulancias, dimensionado > techo, mitigado


def _texto_dimensionamiento(
    ambulancias: int, n_involucrados: int, recortado: bool, mitigado: bool
) -> str:
    """Explica en el fundamento como se dimensionaron las ambulancias."""
    palabra_ambulancia = "ambulancia" if ambulancias == 1 else "ambulancias"
    palabra_involucrado = "involucrado" if n_involucrados == 1 else "involucrados"
    verbo = "Se despacha" if ambulancias == 1 else "Se despachan"
    texto = (
        f" {verbo} {ambulancias} {palabra_ambulancia} "
        f"para {n_involucrados} {palabra_involucrado}."
    )
    if mitigado and n_involucrados > 1:
        texto += (
            " Riesgo bajo: se despacha la mitad de los involucrados "
            "(en los impares, N+1)."
        )
    if recortado:
        texto += (
            " El tope de RN-11 (una ambulancia por persona involucrada) "
            "limita el dimensionamiento."
        )
    return texto


def recomendacion_modelo(
    p_fatal: float, victimas_graves: float, n_involucrados: int
) -> DispatchRecommendation:
    """Recomendacion de despacho a partir de la prediccion del modelo.

    Aplica RN-01..RN-11: la banda efectiva de riesgo gobierna el nivel de
    alerta, el paramedico y el helicoptero; el numero de ambulancias combina
    la formula RN-01 con el dimensionamiento por involucrados de RN-11, que
    es lo que impide sobre-dimensionar un siniestro de una sola persona.
    """
    p_fatal = max(0.0, min(1.0, float(p_fatal)))
    victimas_graves = max(0.0, float(victimas_graves))
    n_involucrados = max(1, int(n_involucrados))

    banda_p = _banda_p_fatal(p_fatal)
    banda_vg = _banda_vg(victimas_graves)
    banda = max(banda_p, banda_vg)

    base = max(AMBULANCIAS_MINIMAS, math.floor(victimas_graves * FACTOR_AMBULANCIAS))
    ambulancias, recortado, mitigado = _dimensionar_ambulancias(
        base, n_involucrados, banda, victimas_graves
    )

    paramedico = banda >= 1
    # RN-07 exige las dos condiciones (P(fatal) > 60 % y VG > 3,0) y ademas mas
    # de un involucrado: un helicoptero para un accidentado unico no se
    # justifica. La banda efectiva usa la semantica "maximo de las dos", que
    # aqui seria una "o" y dispararia el helicoptero sin victimas graves.
    helicoptero = banda_p >= 3 and banda_vg >= 3 and n_involucrados >= 2
    # RN-03 (`VG > 0,5`) mas la banda efectiva: el nivel de alerta y la
    # alerta hospitalaria nunca se contradicen.
    alerta_hospital = banda >= 2 or victimas_graves > UMBRAL_ALERTA_HOSPITAL

    fundamento = (
        f"P(fatal) {_formatear_decimal(p_fatal * 100)} % "
        f"({ETIQUETAS_BANDA_P_FATAL[banda_p]}) y "
        f"{_formatear_decimal(victimas_graves)} víctimas graves estimadas "
        f"({ETIQUETAS_BANDA_VG[banda_vg]})."
    )
    fundamento += _texto_dimensionamiento(
        ambulancias, n_involucrados, recortado, mitigado
    )

    return DispatchRecommendation(
        ambulancias=ambulancias,
        paramedico=paramedico,
        helicoptero=helicoptero,
        alerta_hospital=alerta_hospital,
        fundamento=fundamento,
        nivel_alerta=_nivel_alerta(banda),
    )


def puntaje_degradado(siniestro: Siniestro) -> int:
    """Puntaje de riesgo heurístico del modo degradado.

    Combina geografía (rural), franja horaria, tipo de vehículo y edad del
    involvedor. Es el mismo puntaje que ordena las tres recommendations
    degradadas y que alimenta la heurística de riesgo.
    """
    puntaje = 0
    if not siniestro.urbano:
        puntaje += PESO_RURAL
    if HORA_MADRUGADA_INICIO <= siniestro.hora <= HORA_MADRUGADA_FIN:
        puntaje += PESO_HORARIO_MADRUGADA
    if HORA_EVENIDA_INICIO <= siniestro.hora <= HORA_EVENIDA_FIN:
        puntaje += PESO_HORARIO_EVENIDA
    if any(inv.tipo in TIPOS_PESADOS for inv in siniestro.involucrados):
        puntaje += PESO_VEHICULO_PESADO
    if any(inv.edad >= EDAD_MAYOR_DEGRADADO for inv in siniestro.involucrados):
        puntaje += PESO_ADULTO_MAYOR
    return puntaje


def recomendacion_degradada(siniestro: Siniestro) -> DispatchRecommendation:
    """Recomendacion de despacho sin modelo (modo degradado).

    Es un piso de seguridad, no un sustituto del modelo: no usa ninguna
    prediccion learned y por eso no debe presentarse como resultado del
    sistema predictivo. El numero de ambulancias aplica el mismo acote por
    involucradas de RN-11 que el modo con modelo, para que el piso de
    seguridad no sobre-dimensione un siniestro de una sola persona.
    """
    puntaje = puntaje_degradado(siniestro)
    n_involucrados = len(siniestro.involucrados)

    if puntaje >= UMBRAL_ALERTA_HOSPITAL_DEGRADADO:
        base = 3
        paramedico = True
        alerta_hospital = True
        nivel_alerta = NivelAlerta.ALERTA_HOSPITAL
        fundamento = (
            "Modo degradado: heurística por geografía, franja horaria "
            "y tipo de vehículo."
        )
    elif puntaje >= UMBRAL_REFORZADO_DEGRADADO:
        base = 2
        paramedico = True
        alerta_hospital = False
        nivel_alerta = NivelAlerta.REFORZADO
        fundamento = "Modo degradado: heurística con puntaje de riesgo intermedio."
    else:
        base = 1
        paramedico = False
        alerta_hospital = False
        nivel_alerta = NivelAlerta.ESTANDAR
        fundamento = "Modo degradado: sin factores de riesgo identificados."

    p_fatal, victimas_graves = estimar_riesgo_degradado(siniestro)
    banda = max(_banda_p_fatal(p_fatal), _banda_vg(victimas_graves))
    ambulancias, recortado, mitigado = _dimensionar_ambulancias(
        base, n_involucrados, banda, victimas_graves
    )

    return DispatchRecommendation(
        ambulancias=ambulancias,
        paramedico=paramedico,
        helicoptero=False,
        alerta_hospital=alerta_hospital,
        fundamento=(
            fundamento
            + _texto_dimensionamiento(
                ambulancias, n_involucrados, recortado, mitigado
            )
        ),
        nivel_alerta=nivel_alerta,
    )


def estimar_riesgo_degradado(siniestro: Siniestro) -> tuple[float, float]:
    """Estima riesgo y victimas graves sin modelo (modo degradado).

    Es una heurística **conservadora**: crece de forma lineal con el puntaje
    degradado y se topa para no sobre-dimensionar el despacho. Sirve para que
    la SPA siga mostrando magnitudes plausibles cuando no hay artefactos
    disponibles; nunca debe interpretarse como una prediccion del modelo.
    """
    puntaje = puntaje_degradado(siniestro)
    p_fatal = min(
        P_FATAL_MAXIMO_DEGRADADO, P_FATAL_BASE_DEGRADADO + P_FATAL_POR_PUNTAJE * puntaje
    )
    victimas_graves = min(
        VG_MAXIMO_DEGRADADO, VG_BASE_DEGRADADO + VG_POR_PUNTAJE * puntaje
    )
    return p_fatal, victimas_graves
