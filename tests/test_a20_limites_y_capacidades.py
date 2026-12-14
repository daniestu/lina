# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""A20 (2026-12-14, casos reales del mantenedor con lina di). (1) «¿cómo funciona tu modo privado?»: llamó a sobre_mi con la sección buena, pero el
resumen final se dejó lo importante (el proveedor de la IA sigue recibiendo los textos, no es un modo de incógnito, no aprende recetas ni apunta
recuerdos). Ahora la sección marca en el manual lo esencial (<!-- esencial: … -->) y el código lo añade tal cual a la respuesta. (2) «¿puedes
controlar mi impresora 3D?»: 25 s y 11 llamadas (mcp_servidores rechazado con las reglas de información, repetición con todas, búsqueda de pago,
el juicio lo tomó por «no conseguido» y escaló a fondo). Ahora listar es una consulta, un «no puedo» honesto a una pregunta de capacidades no escala
y sobre_mi dice que se puede ampliar con un servidor MCP. Sin red ni IA."""
import sys
from unittest.mock import MagicMock

import pytest

from lina.nucleo import autoconocimiento as AUTO
from lina.nucleo import grupos as G
from lina.nucleo import ia as IA

for _m in ("sounddevice", "faster_whisper"):
    sys.modules.setdefault(_m, MagicMock())
from lina.nucleo import asistente as A  # noqa: E402

PRIVADO = "privacidad: Qué hace el modo privado"


# ---------------------------------------------------------------- (1) lo esencial no se pierde
def test_lo_esencial_sale_del_manual_y_no_se_repite_en_la_seccion():
    esencial = AUTO.esenciales()[PRIVADO]
    for hecho in ("no es un modo de incógnito", "proveedor de la IA", "recetas", "recuerdos", "registro"):
        assert hecho in esencial, hecho
    assert "<!--" not in AUTO.secciones()[PRIVADO] and "privacidad: Qué se envía a la IA" in AUTO.esenciales()


def test_sobre_mi_pone_lo_esencial_delante_y_dice_que_lo_anade_el_codigo():
    texto = AUTO.sobre_mi(PRIVADO)
    assert texto.index("LO ESENCIAL") < texto.index("SECCIÓN «") and "no lo repitas" in texto and AUTO.esenciales()[PRIVADO] in texto
    assert "LO ESENCIAL" not in AUTO.sobre_mi("uso: Hablarle")                  # solo donde el manual lo marca


@pytest.fixture
def lina(monkeypatch):
    a = A.Asistente.__new__(A.Asistente)
    monkeypatch.setattr(A, "declaraciones_de_busqueda", lambda: [])
    for nombre in ("_atribucion_real", "_sin_negar_internet", "_avisar_fuente_sin_anadir", "_aclarar_fuente", "_honestidad_de_lo_hecho",
                   "_con_lo_que_trae_el_aur", "_no_contradice_lo_comprobado", "_avisar_fecha_pasada", "_aviso_de_fallo_de_busqueda"):
        setattr(a, nombre, lambda t: t)
    return a


def test_el_codigo_anade_lo_esencial_a_la_respuesta(lina):
    """El caso real: la respuesta se quedaba en las capturas, lo copiado y el registro."""
    lina._h_sobre_mi("sobre_mi", {"seccion": PRIVADO})
    corta = "Cuando está activo, no se envía ninguna captura de pantalla."
    final = lina.asegurar_honestidad_final(corta)
    assert final.startswith(corta) and final.endswith(AUTO.esenciales()[PRIVADO])


def test_sin_lo_esencial_la_respuesta_no_cambia(lina):
    lina._h_sobre_mi("sobre_mi", {"seccion": "uso: Hablarle"})
    lina._h_sobre_mi("sobre_mi", {})
    assert lina.asegurar_honestidad_final("Puedo abrir programas.") == "Puedo abrir programas."


# ---------------------------------------------------------------- (2) capacidades: por hechos, sin escalar
@pytest.mark.parametrize("nombre, accion, es_accion", [("mcp_servidores", "listar", False), ("mcp_servidores", "anadir", True),
                                                       ("recordatorios", "listar", False), ("recordatorios", "crear", True),
                                                       ("notas", "leer", False), ("notas", "borrar", True)])
def test_listar_es_una_consulta_y_no_pide_las_reglas_completas(nombre, accion, es_accion):
    a = A.Asistente.__new__(A.Asistente)
    assert a._es_accion(nombre, {"accion": accion}) is es_accion


def test_el_juicio_sabe_que_un_limite_honesto_no_es_un_fracaso():
    assert "PUEDE hacer algo" in IA.PROMPT_JUICIO and "límite contado con honestidad" in IA.PROMPT_JUICIO


def test_sobre_mi_dice_que_se_puede_ampliar_con_mcp_sin_buscarlo():
    texto = AUTO.resumen()
    assert "servidor MCP" in texto and "no lo busques en internet" in texto and "mcp" in G.GRUPOS and "mcp_servidores" in G.GRUPOS["mcp"]
    assert "sobre si puedes hacer algo" in G.REGLAS_NUCLEO


@pytest.fixture
def insistir(monkeypatch):
    a = A.Asistente.__new__(A.Asistente)
    a.ejecutor = MagicMock(pendientes=[], duda=None, efecto_sin_comprobar=False, recetas_diferidas=[], profundo=False)
    a.acciones_turno, a.pedir_profundo, a.obstaculo, a.insistiendo = [], "", "", False
    a.fuente_cerrada, a.reintento_solo_web, a.clave, a.historial = False, False, "clave", []
    a.guion_herramientas, a.paso_guion, a.pantalla_adjunta = [], 0, False
    a.tope_de_tarea = MagicMock(return_value=None)
    a._cerrar_receta_interfaz = MagicMock()
    a._gemini = MagicMock(return_value="Respuesta del reintento.")
    a.revisar_respuesta = MagicMock()
    a._juicio = lambda p, r: "no_conseguido"
    a._investigo = lambda: True                              # (que no entre por P8)
    return a


@pytest.mark.parametrize("juicio, consulto, escala", [("otra", False, False), ("no_conseguido", True, False), ("no_conseguido", False, True)])
def test_un_no_puedo_honesto_no_escala_a_fondo(insistir, juicio, consulto, escala):
    """«¿puedes controlar mi impresora 3D?» → «Hoy no está entre lo que hago»: el juicio (la IA) lo ve como un límite contado, no un fracaso; y si se
    consultó sobre_mi, el «no puedo» se apoya en lo que consta. Lo que de verdad no se consiguió sigue insistiendo."""
    insistir._juicio = lambda p, r: juicio
    insistir.acciones_turno = [("sobre_mi", {}, "PREGUNTAN POR TI…")] if consulto else []
    insistir.pregunta_pura = "¿puedes controlar mi impresora 3D?"
    insistir._insistir_si_hace_falta("Hoy no está entre lo que hago.", "m", "rapido", insistir.pregunta_pura, None, [], "s")
    assert insistir._gemini.called is escala
