# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""A19 (2026-12-13, probado en vivo por el mantenedor): las preguntas sobre la propia Lina. Casos reales: «¿cómo funciona tu modo privado?» contestó solo
«evita capturas y solo puedes quitarlo tú» (una llamada, sin la ayuda), y «¿puedes controlar mi impresora 3D?» cargó mcp y sistema, llamó a red y supuso
«si usa OctoPrint o Klipper…» (6 llamadas). La ayuda solo llegaba si la frase encajaba con la lista _SOBRE_MI, y ninguna de las dos encajaba. Ahora la
IA tiene sobre_mi en el núcleo y la llama cuando entiende que le preguntan por ella; lo que devuelve sale de las herramientas de verdad y de las
secciones de los manuales que van con Lina. La lista sigue como atajo. Sin red ni IA."""
import sys
from unittest.mock import MagicMock

import pytest

from lina.nucleo import autoconocimiento as AUTO
from lina.nucleo import declaraciones as D
from lina.nucleo import grupos as G
from lina.nucleo import turnos as TU

PRIVADO = "privacidad: Qué hace el modo privado"


def _decl():
    return next(d for d in D.DECLARACIONES if d["name"] == "sobre_mi")


def test_sobre_mi_esta_en_el_nucleo_y_las_reglas_la_nombran():
    assert "sobre_mi" in G.NUCLEO and "sobre_mi (antes de contestar cualquier pregunta sobre ti o sobre si puedes hacer algo)" in G.REGLAS_NUCLEO
    assert "la diga como la diga" in _decl()["description"] and "si no consta, di que no lo sabes" in _decl()["description"]


def test_las_secciones_se_generan_de_los_manuales():
    """Ni una escrita a mano: cada sección de primer nivel de cada manual, y la herramienta las ofrece todas."""
    secciones = AUTO.secciones()
    esperadas = set()
    for m in AUTO.manuales():
        for linea in (AUTO.CARPETA / f"{m}.md").read_text(encoding="utf-8").splitlines():
            if linea.startswith("## "):
                esperadas.add(m)
    assert {s.split(": ", 1)[0] for s in secciones} == esperadas and PRIVADO in secciones
    assert _decl()["parameters"]["properties"]["seccion"]["enum"] == list(secciones)


def test_el_modo_privado_se_cuenta_con_lo_que_hace_de_verdad():
    """Lo que hace el modo privado según S10 (y sus pruebas, tests/test_s10_modo_privado.py) y que no es un modo de incógnito: todo sale de la sección."""
    texto = AUTO.sobre_mi(PRIVADO)
    for hecho in ("captura", "Oye Lina", "journalctl", "No aprendo recetas", "No apunto nada nuevo en la memoria", "No es un modo de incógnito",
                  "El proveedor de la IA sigue recibiendo tus preguntas"):
        assert hecho in texto, hecho
    assert texto.startswith(AUTO.resumen()) and "no añadas nada que no esté aquí" in texto


def test_sin_seccion_da_lo_que_puede_hacer_y_que_diga_que_no_lo_sabe():
    """«¿Puedes controlar mi impresora 3D?»: lo que consta son sus herramientas y grupos; lo que no está, que diga que no lo sabe o que no se puede."""
    texto = AUTO.sobre_mi()
    assert texto == AUTO.resumen() and "Si no consta, di que no lo sabes" in texto and "no lo supongas" in texto


def test_una_seccion_que_no_existe_no_se_adivina():
    texto = AUTO.sobre_mi("privacidad: el modo invisible")
    assert "No hay ninguna sección «privacidad: el modo invisible»" in texto and PRIVADO in texto


def test_es_una_consulta_no_una_accion():
    """Con las reglas solo de información (E1c) no pide las reglas completas, ni cuenta como hacer algo."""
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    assert "sobre_mi" in A.Asistente.SOLO_CONSULTA and "sobre_mi" in TU.HERRAMIENTAS_DE_INFORMAR
    assert A.Asistente._HERRAMIENTAS["sobre_mi"] is A.Asistente._h_sobre_mi


def test_la_herramienta_devuelve_la_seccion_pedida(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    monkeypatch.setattr(A, "declaraciones_de_busqueda", lambda: [{"name": "buscar_web"}])
    texto = a._h_sobre_mi("sobre_mi", {"seccion": PRIVADO})
    assert "No es un modo de incógnito" in texto and "buscar_web" in texto


@pytest.mark.parametrize("frase", ["¿Cómo funciona tu modo privado?", "¿Puedes controlar mi impresora 3D?"])
def test_la_lista_solo_acelera(frase):
    """Los dos casos reales no encajan con la lista (no hace falta: los entiende la IA con sobre_mi); lo que sí encaja se adelanta sin gastar llamada."""
    assert not G.pregunta_por_mi(frase)
    assert G.pregunta_por_mi("¿Qué puedes hacer?")
