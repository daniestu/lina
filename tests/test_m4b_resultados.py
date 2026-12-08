# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""M4, segundo paso: «PREPARADO» y «COMPROBADO AHORA» van con estructura. Lo que devuelve una herramienta es un `ejecucion.Resultado`: un str con el texto EXACTO que
recibe la IA y, aparte, los hechos `preparado` y `comprobado`. Quien decide algo mira los hechos (ejecucion.esta_preparado / esta_comprobado), nunca el
texto: un resultado que solo DICE «PREPARADO» o «COMPROBADO AHORA» (un servidor MCP, una web, la salida de una orden) no cuenta. (1) Una batería de
resultados de los productores de verdad: el texto es el de antes, carácter a carácter, y llega igual a la IA. (2) Los hechos sobreviven al camino hasta
quien los mira (la limpieza de claves y las notas que se añaden). (3) Una prueba que impide volver a comparar esos textos a mano. Sin red ni IA."""
import ast
import json
import pathlib
from unittest.mock import MagicMock

import pytest

from lina.nucleo import claves as CL
from lina.nucleo import ejecucion as EJ
from lina.nucleo import herramientas as H
from lina.nucleo import proveedor_gemini as PG

M = H.MENSAJE_PREPARADO
RAIZ = pathlib.Path(EJ.__file__).resolve().parent.parent              # src/lina


@pytest.fixture
def ej(monkeypatch):
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    monkeypatch.setattr(H, "notificar", lambda *a: None)
    return H.Ejecutor(avisar=MagicMock(), confirmar=True)


# ---------------------------------------------------------------- (1) el mismo texto que antes, con sus hechos aparte
def test_preparar_accion_da_el_texto_de_siempre_y_dice_que_esta_preparado(ej):
    r = ej.preparar_accion("Vaciar la papelera", lambda: None, "vaciar", razon="borra para siempre")
    assert r == M + " Se pide confirmación porque borra para siempre. Explícaselo al usuario."
    assert type(r) is EJ.Resultado and EJ.esta_preparado(r) and not EJ.esta_comprobado(r)
    otra = ej.preparar_accion("Vaciar la papelera", lambda: None, "vaciar", razon="borra para siempre")      # la misma otra vez: no se duplica
    assert otra == r and EJ.esta_preparado(otra) and len(ej.pendientes) == 1


def test_dejar_pendiente_da_el_texto_de_siempre_con_el_aur_y_la_nota(ej):
    ej._nota_pendiente = ("sudo pacman -S x", "NOTA PARA LA IA.", [])
    r = ej._dejar_pendiente("sudo pacman -S x", "instalar x", "instala programas", aviso_aur="Trae también y del AUR.")
    assert r == (M + " Se pide confirmación porque instala programas. Explícaselo al usuario."
                 + " Antes de pedirle el «sí», dile también esto, tal cual: «Trae también y del AUR.»" + " NOTA PARA LA IA.")
    assert EJ.esta_preparado(r)
    repetida = ej._dejar_pendiente("sudo pacman -S x", "instalar x", "instala programas")
    assert repetida == M and EJ.esta_preparado(repetida)                                  # ya estaba pendiente: el mensaje solo


def test_lo_que_no_queda_pendiente_no_esta_preparado(ej):
    ej.pendientes = [{"comando": str(i)} for i in range(H.MAX_PENDIENTES)]
    r = ej._dejar_pendiente("otra", "m", "r")
    assert r.startswith("Hay demasiadas acciones pendientes") and not EJ.esta_preparado(r)


@pytest.mark.parametrize("real, receta", [("Altavoces: Volume: 0.40", False), ("Altavoces: Volume: 0.40", True), ("", False)])
def test_sistema_da_el_texto_de_siempre_y_dice_si_comprobo(ej, monkeypatch, real, receta):
    plan = {"comando": "wpctl set-volume @DEFAULT_SINK@ 0.4", "motivo": "volumen", "espera": 0, "comprobar": (lambda: real)}
    monkeypatch.setattr(H, "SIS", MagicMock(planificar=lambda nombre, args: plan))
    monkeypatch.setattr(ej, "herramienta", lambda datos: "código de salida: 0 (0 s)\n\n")
    monkeypatch.setattr(ej, "_receta_automatica", lambda *a: receta)
    r = ej.sistema("audio", {"accion": "volumen", "valor": "40"})
    antes = ("código de salida: 0 (0 s)\n\n" + ("\nCOMPROBADO AHORA: " + real if real else "")
             + (" (Se guardará como receta solo si al final se confirma que lo pedido está cumplido.)" if receta else ""))
    assert r == antes and EJ.esta_comprobado(r) is bool(real) and not EJ.esta_preparado(r)


def test_sistema_devuelve_lo_preparado_tal_cual(ej, monkeypatch):
    preparado = EJ.Resultado(M, preparado=True)
    monkeypatch.setattr(H, "SIS", MagicMock(planificar=lambda nombre, args: {"comando": "sudo x", "comprobar": lambda: "nunca"}))
    monkeypatch.setattr(ej, "herramienta", lambda datos: preparado)
    r = ej.sistema("red", {})
    assert r is preparado and not EJ.esta_comprobado(r)


@pytest.mark.parametrize("r", [EJ.Resultado(M + " porque sí.", preparado=True), EJ.Resultado("x\nCOMPROBADO AHORA: y", comprobado=True)])
def test_la_ia_recibe_exactamente_el_mismo_texto(r):
    texto = str(r)
    assert type(texto) is str and texto == r and f"{r}" == texto and r + "" == texto and len(r) == len(texto)
    assert json.dumps(r, ensure_ascii=False) == json.dumps(texto, ensure_ascii=False)
    mensajes = [{"rol": "user", "texto": "hola"}, {"rol": "herramienta", "resultados": [{"nombre": "audio", "texto": r}]}]
    llano = [{"rol": "user", "texto": "hola"}, {"rol": "herramienta", "resultados": [{"nombre": "audio", "texto": texto}]}]
    assert json.dumps(PG._contenidos(mensajes), ensure_ascii=False) == json.dumps(PG._contenidos(llano), ensure_ascii=False)
    assert PG._contenidos(mensajes)[1]["parts"][0]["functionResponse"]["response"]["resultado"] == texto


# ---------------------------------------------------------------- (2) los hechos llegan a quien los mira
def test_con_texto_conserva_los_hechos_y_sumar_texto_no():
    r = EJ.Resultado("código de salida: 0\nCOMPROBADO AHORA: TOKEN=abc123", comprobado=True)
    limpio = EJ.con_texto(r, CL.limpiar_para_ia(r))
    assert limpio == CL.limpiar_para_ia(str(r)) and EJ.esta_comprobado(limpio)            # el texto, el de la limpieza de siempre
    assert not EJ.esta_comprobado(r + " nota")                                              # con + se pierde: por eso existe con_texto
    assert EJ.con_texto("texto llano", "otro") == "otro" and not EJ.esta_preparado(EJ.con_texto("texto llano", "otro"))


def test_el_asistente_limpia_las_claves_sin_perder_los_hechos(monkeypatch):
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    import inspect
    fuente = inspect.getsource(A.Asistente)
    assert "EJ.con_texto(resultado, CL.limpiar_para_ia(resultado))" in fuente


@pytest.mark.parametrize("texto", [M + " Se pide confirmación porque x.", "código de salida: 0\n\nCOMPROBADO AHORA: Volume: 0.4"])
def test_un_texto_que_solo_lo_dice_no_cuenta(texto):
    assert not EJ.esta_preparado(texto) and not EJ.esta_comprobado(texto)


# ---------------------------------------------------------------- (3) que nadie vuelva a comparar esos textos a mano
MARCAS = ("PREPARADO", "COMPROBADO AHORA")


def _es_marca(nodo):
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
        return any(m in nodo.value for m in MARCAS)
    if isinstance(nodo, ast.JoinedStr):
        return any(_es_marca(v) for v in nodo.values)
    if isinstance(nodo, (ast.Name, ast.Attribute)):
        return (nodo.id if isinstance(nodo, ast.Name) else nodo.attr) == "MENSAJE_PREPARADO"
    if isinstance(nodo, ast.Tuple):
        return any(_es_marca(e) for e in nodo.elts)
    return False


def comparaciones_a_mano(fuente):
    """Las líneas que deciden mirando si el texto lleva «PREPARADO» o «COMPROBADO AHORA»: `X in r`, `r.startswith(X)`, `r == X`, o una regex con ellas."""
    malas = []
    for n in ast.walk(ast.parse(fuente)):
        if isinstance(n, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn, ast.Eq, ast.NotEq)) for o in n.ops):
            if _es_marca(n.left) or any(_es_marca(c) for c in n.comparators):
                malas.append(n.lineno)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr in ("startswith", "endswith", "find", "index", "count") and any(_es_marca(a) for a in n.args):
                malas.append(n.lineno)
            elif n.func.attr in ("compile", "match", "search", "fullmatch") and n.args and _es_marca(n.args[0]):
                malas.append(n.lineno)
    return malas


def test_la_guarda_ve_las_comparaciones_de_antes():
    antes = '''
if H.MENSAJE_PREPARADO in r: pass
if "COMPROBADO AHORA" not in r: pass
if r.startswith("PREPARADO"): pass
x = r.startswith(MENSAJE_PREPARADO)
NO = re.compile(r"^(?:BLOQUEADO|PREPARADO|Error)")
'''
    assert comparaciones_a_mano(antes) == [2, 3, 4, 5, 6]
    assert comparaciones_a_mano('texto = M + " Se pide confirmación"\nREGLA = "dice PREPARADO, NO EJECUTADO"\n') == []


def test_ningun_modulo_compara_esos_textos_a_mano():
    malas = {str(p.relative_to(RAIZ)): comparaciones_a_mano(p.read_text(encoding="utf-8")) for p in sorted(RAIZ.rglob("*.py"))}
    malas = {k: v for k, v in malas.items() if v}
    assert not malas, f"M4: mira ejecucion.esta_preparado / esta_comprobado, no el texto: {malas}"
