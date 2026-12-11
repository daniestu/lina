# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P11 (2026-12-11, aprobado por el mantenedor): (1) con la clave gratuita lenta o saturada (tiempo agotado, 500, 503), la de pago va delante unos
minutos; se vuelve con una sola llamada de prueba; la duración se alarga si la prueba falla y se acorta si sale bien; el 429 del cupo diario y el tope de
gasto, como estaban; se apunta en el registro. Todo con llamadas simuladas: ninguna prueba llama a la IA ni usa una clave de verdad. (2) Una orden sobre
lo mismo que una tarea que sigue en segundo plano espera a que acabe. (3) La consulta «lo más parecido» que contesta «ninguno» no se repite con la
otra clave (caso real del 2026-12-11: dos líneas iguales, la segunda con la de pago)."""
import sys
from unittest.mock import MagicMock

import pytest

from lina.nucleo import gratuita_lenta as GL
from lina.nucleo import herramientas as H
from lina.nucleo import registro


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    GL.reiniciar()
    dicho = []
    monkeypatch.setattr(registro, "log", lambda m, *a, **k: dicho.append(m))
    yield dicho
    GL.reiniciar()


# ---------------------------------------------------------------- (1) el modo, por hechos
def test_entra_con_la_gratuita_lenta_y_pone_delante_la_de_pago(limpio):
    assert GL.ordenar("rapido", "G", "P", ahora=0) is None                       # de normal, manda el orden de siempre
    GL.observar("gratis", "lento", "503", ahora=0, pago_disponible=True)
    assert GL.activo() and GL.ordenar("rapido", "G", "P", ahora=10) == ["P", "G"] and GL.ordenar("mini", "G", "P", ahora=10) == ["P", "G"]
    assert GL.ordenar("profundo", "G", "P", ahora=10) is None                    # lo «a fondo» ya iba con la de pago delante
    assert any("Clave gratuita lenta o saturada (503)" in m and "3 min" in m for m in limpio)


@pytest.mark.parametrize("nombre, hecho, pago", [("pago", "lento", True), ("gratis", "ok", True), ("gratis", "lento", False), ("gratis", "429", True)])
def test_no_entra_por_otra_cosa(nombre, hecho, pago):
    """La de pago lenta, una respuesta buena, sin clave de pago con saldo (tope de gasto, medidas) o un 429: nada cambia."""
    GL.observar(nombre, hecho, ahora=0, pago_disponible=pago)
    assert not GL.activo()


def test_al_acabar_una_sola_llamada_de_prueba_y_si_sale_bien_vuelve(limpio):
    GL.observar("gratis", "lento", "tiempo agotado", ahora=0, pago_disponible=True)
    fin = GL.DURACION_BASE_SEG
    assert GL.ordenar("rapido", "G", "P", ahora=fin + 1) == ["G", "P"]          # la prueba
    assert GL.ordenar("mini", "G", "P", ahora=fin + 2) == ["P", "G"]            # mientras tanto, las demás con la de pago
    GL.observar("gratis", "ok", ahora=fin + 3)
    assert not GL.activo() and GL.ordenar("rapido", "G", "P", ahora=fin + 4) is None
    assert any("la pruebo otra vez con una sola llamada" in m for m in limpio) and any("ha respondido bien" in m for m in limpio)


def test_se_alarga_si_la_prueba_falla_y_se_acorta_si_sale_bien(limpio):
    t = 0
    GL.observar("gratis", "lento", ahora=t, pago_disponible=True)
    duraciones = []
    for _ in range(6):                                                           # cada prueba que falla: el doble, hasta el tope
        t = GL._estado["hasta"] + 1
        GL.ordenar("rapido", "G", "P", ahora=t)
        GL.observar("gratis", "lento", ahora=t, pago_disponible=True)
        duraciones.append(GL._estado["hasta"] - t)
    assert duraciones == [360, 720, 1440, 1800, 1800, 1800]
    t = GL._estado["hasta"] + 1
    GL.ordenar("rapido", "G", "P", ahora=t)
    GL.observar("gratis", "ok", ahora=t)                                         # sale bien: un escalón menos para la próxima vez
    GL.observar("gratis", "lento", ahora=t + 5, pago_disponible=True)
    assert GL._estado["hasta"] - (t + 5) == 1800 and GL._estado["nivel"] == 5
    assert any("sigo con la de pago delante" in m for m in limpio)


def test_una_prueba_que_no_deja_ningun_hecho_no_bloquea_las_siguientes():
    GL.observar("gratis", "lento", ahora=0, pago_disponible=True)
    fin = GL.DURACION_BASE_SEG
    assert GL.ordenar("rapido", "G", "P", ahora=fin + 1) == ["G", "P"]
    assert GL.ordenar("rapido", "G", "P", ahora=fin + 1 + GL.PRUEBA_CADUCA_SEG + 1) == ["G", "P"]


def test_claves_para_lo_usa_y_el_tope_de_gasto_manda(monkeypatch):
    from lina.nucleo import presupuesto as PRES
    monkeypatch.setattr(PRES, "_claves", {"gratis": "G", "pago": "P"})
    monkeypatch.setattr(PRES, "pago_disponible", lambda: True)
    assert PRES.claves_para("rapido") == ["G", "P"]
    GL.observar("gratis", "lento", pago_disponible=True)
    assert PRES.claves_para("rapido") == ["P", "G"] and PRES.claves_para("profundo") == ["P", "G"]
    monkeypatch.setattr(PRES, "pago_disponible", lambda: False)                  # tope de gasto alcanzado: solo la gratuita, como siempre
    assert PRES.claves_para("rapido") == ["G"]


@pytest.mark.parametrize("error, cuenta", [(("red", None, "HTTPSConnectionPool: Read timed out. (read timeout=8)"), True),
                                           (("servidor", 503, "error 503 UNAVAILABLE"), True),
                                           (("red", None, "Connection refused"), False),
                                           (("cuota", 429, "error 429 | cuota=GenerateRequestsPerDayPerProjectPerModel-FreeTier"), False)])
def test_que_cuenta_como_lenta(monkeypatch, error, cuenta):
    from lina.nucleo import ia as IA
    monkeypatch.setattr(IA.PRES, "nombre_de", lambda c: "gratis")
    monkeypatch.setattr(IA.PRES, "pago_disponible", lambda: True, raising=False)
    IA._observar_gratuita("G", IA.PROV.ErrorIA(*error))
    assert GL.activo() is cuenta


def test_con_llamadas_simuladas_la_siguiente_peticion_va_directa_a_la_de_pago(monkeypatch, limpio):
    """De punta a punta, sin red: la gratuita agota el tiempo; responde la de pago; la siguiente petición ya no espera a la gratuita (ni sus 8 s)."""
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    from lina.nucleo import ia as IA
    from lina.nucleo import presupuesto as PRES
    a = A.Asistente.__new__(A.Asistente)
    a.clave = "G"
    monkeypatch.setattr(a, "_sincronizar_ia", lambda: None, raising=False)
    monkeypatch.setattr(PRES, "_claves", {"gratis": "G", "pago": "P"})
    monkeypatch.setattr(PRES, "pago_disponible", lambda: True)
    monkeypatch.setattr(PRES, "registrar", lambda *x, **k: None)
    monkeypatch.setattr(IA, "_pausa_modelo", {})
    monkeypatch.setattr(IA, "_fallos_red", {})
    vistas = []

    def turno(prov, clave, modelo, sistema, mensajes, herramientas=None, timeout=None, **k):
        vistas.append((clave, timeout))
        if clave == "G":
            return IA.PROV.ErrorIA("red", None, "HTTPSConnectionPool: Read timed out. (read timeout=8)")
        return MagicMock(llamadas=[], texto="Con la de pago.", uso={}, modelo_real=None)
    monkeypatch.setattr(IA, "_turno_medido", turno)
    monkeypatch.setattr(A, "preguntar_ia", IA.preguntar_ia)
    assert a._gemini("rapido", "gemini-flash-lite-latest", "hola", None) == "Con la de pago."
    assert [c for c, _ in vistas] == ["G", "P"] and vistas[0][1] == A.TIMEOUT_PRIMERA_CLAVE
    vistas.clear()
    assert a._gemini("rapido", "gemini-flash-lite-latest", "otra", None) == "Con la de pago."
    assert vistas == [("P", 20)]                                                  # directa, con su tiempo de siempre (no los 8 s de la primera)
    assert any("uso la de pago delante" in m for m in limpio)


def test_las_medidas_no_usan_la_de_pago(monkeypatch):
    """Dentro de una medida solo hay clave gratuita (solo_clave_gratuita): sin clave de pago, el modo no entra ni cambia el orden."""
    from lina.nucleo import presupuesto as PRES
    monkeypatch.setattr(PRES, "_claves", {"gratis": "G", "pago": ""})
    GL.observar("gratis", "lento")
    assert not GL.activo() and PRES.claves_para("rapido") == ["G"]


# ---------------------------------------------------------------- (2) lo que sigue en segundo plano
@pytest.mark.parametrize("nueva, en_marcha, misma", [
    ("pacman -Q zarandaja-bin", "paru -S --noconfirm zarandaja-bin", True),        # comprobar lo que se está instalando
    ("zarandaja", "paru -S --noconfirm zarandaja-bin", True),                      # abrirlo antes de que acabe
    ("sudo pacman -S frobnicador", "paru -S --noconfirm zarandaja-bin", True),     # otro gestor a la vez: la base de paquetes es una
    ("systemctl --user status frob.service", "systemctl --user restart frob.service", True),
    ("ls ~/Documentos", "paru -S --noconfirm zarandaja-bin", False),
    ("zara", "paru -S --noconfirm zarandaja-bin", False),                          # un trozo cualquiera no es lo mismo
    ("pip install frobnicador", "flatpak install -y flathub org.zarandaja.App", False),
])
def test_sobre_lo_mismo_por_hechos(nueva, en_marcha, misma):
    assert H.sobre_lo_que_sigue_en_marcha(nueva, en_marcha) is misma


class Proceso:
    def __init__(self, vueltas, rc=0):
        self.vueltas, self.rc = vueltas, rc

    def poll(self):
        if self.vueltas <= 0:
            return self.rc
        self.vueltas -= 1
        return None


@pytest.fixture
def ej(monkeypatch):
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    monkeypatch.setattr(H, "_en_marcha", {})
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    e.nueva_tarea()
    e.vistas = []
    monkeypatch.setattr(e, "_herramienta_vista", lambda args: e.vistas.append(args["comando"]) or "código de salida: 0 (0 s)\n\nzarandaja-bin 1.0")
    return e


def test_espera_a_que_acabe_y_luego_comprueba(ej, monkeypatch):
    H._en_marcha[1] = (Proceso(vueltas=3), "paru -S --noconfirm zarandaja-bin", 0)
    dormido = []
    monkeypatch.setattr(H.time, "sleep", dormido.append)
    r = ej.herramienta({"comando": "pacman -Q zarandaja-bin", "motivo": "comprobar"})
    assert ej.vistas == ["pacman -Q zarandaja-bin"] and r.startswith("[Antes se ha esperado") and "código de salida 0" in r and "zarandaja-bin 1.0" in r
    assert dormido == [0.5, 0.5]                                                  # esperó a que el proceso acabara (sondeo cada 0,5 s)


def test_si_no_acaba_a_tiempo_no_lanza_nada(ej, monkeypatch):
    H._en_marcha[1] = (Proceso(vueltas=10 ** 9), "paru -S --noconfirm zarandaja-bin", 0)
    relojes = iter([0, 0, H.ESPERA_EN_MARCHA_SEG + 1])
    monkeypatch.setattr(H.time, "monotonic", lambda: next(relojes))
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    r = ej.herramienta({"comando": "zarandaja", "motivo": "abrir"})
    assert r.startswith("NO EJECUTADO: sigue en marcha") and ej.vistas == []


def test_lo_que_no_es_sobre_lo_mismo_no_espera(ej):
    H._en_marcha[1] = (Proceso(vueltas=10 ** 9), "paru -S --noconfirm zarandaja-bin", 0)
    assert ej.herramienta({"comando": "ls ~/Documentos", "motivo": "mirar"}).startswith("código de salida: 0") and ej.vistas == ["ls ~/Documentos"]


def test_lo_que_ya_acabo_no_cuenta(ej):
    H._en_marcha[1] = (Proceso(vueltas=0), "paru -S --noconfirm zarandaja-bin", 0)
    assert ej.herramienta({"comando": "pacman -Q zarandaja-bin", "motivo": "m"}).startswith("código de salida: 0")
    assert H.tareas_en_marcha() == [] and H._en_marcha == {}


# ---------------------------------------------------------------- (3) «ninguno» es una respuesta
def test_ninguno_no_se_repite_con_la_otra_clave(monkeypatch):
    from lina.nucleo import ia as IA
    monkeypatch.setattr(IA, "_mini_consulta_json", lambda *a, **k: ({"decision": "ninguno", "nombre": ""}, "m"))
    assert IA.elegir_lo_mas_parecido_ia("G", "Pon Zxqv", [("Otra cosa", "")], []) == ("ninguno", "")
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    monkeypatch.setattr(a, "_claves", lambda modo: ["G", "P"], raising=False)
    llamadas = []
    r = a._con_claves("mini", lambda clave, *x: llamadas.append(clave) or IA.elegir_lo_mas_parecido_ia(clave, *x), "Pon Zxqv", [("Otra cosa", "")], [])
    assert r == ("ninguno", "") and llamadas == ["G"]


def test_con_ninguno_no_suena_nada(ej, monkeypatch):
    monkeypatch.setattr(ej, "_herramienta_vista", lambda args: H.Ejecutor._herramienta_vista(ej, args))
    vistas = []
    monkeypatch.setattr(ej, "_herramienta", lambda args: vistas.append(args["comando"]) or "código de salida: 3 (1 s)\n\nNo encuentro «Zxqv».\n"
                        "[candidato] Otra cosa · ? · https://www.youtube.com/watch?v=aaa")
    ej.pregunta_pura = "Pon una canción de Zxqv"
    ej.elegir_parecido = lambda *a: ("ninguno", "")
    r = str(ej.herramienta({"comando": "lina musica poner Zxqv", "motivo": "m"}))
    assert r.startswith("código de salida: 3") and vistas == ["lina musica poner Zxqv"]      # sin red ni sonido: _herramienta es falsa


def test_el_revisor_de_una_sola_clave_tambien_usa_la_de_pago_en_el_modo(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    from lina.nucleo import presupuesto as PRES
    a = A.Asistente.__new__(A.Asistente)
    a.clave = "G"
    monkeypatch.setattr(PRES, "_claves", {"gratis": "G", "pago": "P"})
    monkeypatch.setattr(PRES, "pago_disponible", lambda: True)
    assert a._clave_primera() == "G"
    GL.observar("gratis", "lento", pago_disponible=True)
    assert a._clave_primera() == "P"
