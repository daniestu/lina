# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""S12: lo del caso 7 de la prueba en vivo. Un «no he podido» en una pregunta lanzó un reintento a fondo con comandos sobre la carpeta personal. Ahora insistir en una pregunta solo
admite la web, con el modelo rápido y hasta 60 s; las órdenes insisten como siempre. Sin red ni IA: `_gemini` simulado."""
import sys
from unittest.mock import MagicMock

import pytest

PREGUNTA = "¿qué dice la página de pruebas?"
ORDEN = "abre Steam"
WEB = {"name": "buscar_web"}
LEER = {"name": "leer_web"}
HERRAMIENTAS = [WEB, LEER, {"name": "ejecutar_comando"}, {"name": "mas_herramientas"}, {"name": "pensar_a_fondo"}]
LECTURA = ("ejecutar_comando", {"comando": "ls ~/Documentos"}, "código de salida: 0")
CAMBIO = ("ejecutar_comando", {"comando": "kwriteconfig6 --key a b"}, "código de salida: 1 (0 s)\n\nNo such key")


@pytest.fixture
def lina(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.ejecutor = MagicMock(pendientes=[], duda=None, efecto_sin_comprobar=False, recetas_diferidas=[], profundo=False)
    a.acciones_turno, a.pedir_profundo, a.obstaculo, a.insistiendo = [], "", "", False
    a.fuente_cerrada, a.reintento_solo_web, a.clave, a.historial = False, False, "clave", []
    a.guion_herramientas, a.paso_guion = [], 0
    a.pantalla_adjunta = False
    a.tope_de_tarea = MagicMock(return_value=None)
    a._cerrar_receta_interfaz = MagicMock()
    a._avisar_voz = MagicMock()
    a._gemini = MagicMock(return_value="Respuesta del reintento.")
    a.revisar_respuesta = MagicMock()
    a._juicio = lambda peticion, texto: "no_conseguido" if texto.startswith("No he podido") else "otra"    # P2: lo entiende la IA (aquí, simulada)
    a.consultas_pide = []
    a._pide_hacer = lambda peticion: a.consultas_pide.append(peticion) or a.pide        # P2: ¿hacer o saber? Lo entiende la IA (aquí, simulada)
    a.pide = "saber"
    monkeypatch.setattr(A.IAC, "modelos", lambda grupo: [grupo])
    monkeypatch.setattr(A, "verificar_cumplimiento", lambda *x, **k: False)
    a.A = A
    return a


def _insistir(a, peticion, respuesta="No he podido leer esa página."):
    a.pregunta_pura = peticion
    return a._insistir_si_hace_falta(respuesta, "ligero", "rapido", peticion, None, list(HERRAMIENTAS), "sistema")


def _llamada(a):
    args, k = a._gemini.call_args
    return args, k


def test_una_pregunta_insiste_solo_con_la_web_y_el_modelo_rapido(lina):
    r, modelo = _insistir(lina, PREGUNTA)
    args, k = _llamada(lina)
    assert r == "Respuesta del reintento." and args[0] == "rapido" and k["herramientas"] == [WEB, LEER]
    assert lina.reintento_solo_web is True and lina.max_tiempo == lina.A.TIEMPO_INSISTIR_SIN_AJUSTES == 60
    assert k["timeout"] == lina.A.TIMEOUT_INSISTIR_SIN_AJUSTES


def test_la_nota_no_lleva_el_no_pares_ni_la_instalacion(lina):
    _insistir(lina, PREGUNTA)
    nota = _llamada(lina)[0][2]
    assert "Solo puedes usar buscar_web y leer_web" in nota
    for prohibido in ("no pares", "instala", "mcp_servidores", "Tienes ordenador"):
        assert prohibido not in nota
    lina._avisar_voz.assert_not_called()


def test_con_lecturas_previas_sigue_siendo_pregunta(lina):
    lina.acciones_turno = [LECTURA]
    _insistir(lina, PREGUNTA)
    assert lina.reintento_solo_web is True


@pytest.mark.parametrize("nombre", ["ejecutar_comando", "mas_herramientas", "pensar_a_fondo", "abrir_app", "buscar_archivos"])
def test_el_codigo_rechaza_lo_demas_aunque_la_ia_lo_pida(lina, nombre):
    lina.reintento_solo_web = True
    lina._ejecutar_herramienta = MagicMock(side_effect=AssertionError("no debía ejecutarse"))
    assert "sin más herramientas" in lina.ejecutar_herramienta(nombre, {"comando": "grep -rn x ~"})


@pytest.mark.parametrize("nombre", ["buscar_web", "leer_web"])
def test_la_web_si_se_ejecuta(lina, nombre):
    lina.reintento_solo_web = True
    lina.crono = None
    lina._ejecutar_herramienta = MagicMock(return_value="ok")
    assert lina.ejecutar_herramienta(nombre, {}) == "ok"


def test_una_orden_insiste_como_siempre(lina):
    _insistir(lina, ORDEN)
    args, k = _llamada(lina)
    assert args[0] == "profundo" and k["herramientas"] == HERRAMIENTAS and lina.reintento_solo_web is False
    assert "Cambia de estrategia" in args[2] and "no pares" not in args[2]                      # P2: otra estrategia, no «no pares»


def test_una_pregunta_con_la_que_se_intento_cambiar_algo_insiste_como_siempre(lina):
    lina.acciones_turno = [CAMBIO]
    _insistir(lina, "¿puedes cambiar el tema?")
    assert lina.reintento_solo_web is False and _llamada(lina)[1]["herramientas"] == HERRAMIENTAS


def test_con_una_duda_de_un_cambio_insiste_como_siempre(lina):
    lina.ejecutor.duda = "no se ha podido comprobar"
    _insistir(lina, PREGUNTA, "Hecho.")
    assert lina.reintento_solo_web is False and _llamada(lina)[0][0] == "profundo"


def test_si_la_ia_pidio_pensar_conserva_su_modelo_pero_no_las_herramientas(lina):
    lina.pedir_profundo = "es difícil"
    _insistir(lina, PREGUNTA, "Déjame pensarlo: la respuesta es que depende de tres cosas.")
    args, k = _llamada(lina)
    assert args[0] == "profundo" and k["herramientas"] == [WEB, LEER] and lina.reintento_solo_web is True


def test_lee_esa_pagina_si_la_web_bloquea_insiste_como_siempre(lina):
    lina.obstaculo = "leer la página https://ejemplo.test/p: la web no deja leerla a un programa"
    _insistir(lina, "lee la pagina")
    assert lina.reintento_solo_web is False and _llamada(lina)[0][0] == "profundo" and "NO repitas lo que ya ha fallado" in _llamada(lina)[0][2]


def test_preguntar_por_una_pagina_que_bloquea_se_queda_en_la_web(lina):
    lina.obstaculo = "leer la página https://ejemplo.test/p: la web no deja leerla a un programa"
    _insistir(lina, PREGUNTA)
    assert lina.reintento_solo_web is True and _llamada(lina)[1]["herramientas"] == [WEB, LEER]


CORTESIA = ["¿Puedes abrir Steam?", "¿Me abres Steam?", "¿Podrías subir el volumen?", "¿Me puedes poner música?", "¿Quieres cerrar el navegador?", "¿Te importa apagar la pantalla?",
            "¿Sabrías instalar VLC?", "¿Me subes el volumen?", "¿Me pones una canción?", "¿Te importaría bajar el brillo?", "¿Puedes reiniciar el Bluetooth?", "Oye, ¿podrías quitar el sonido?",
            "¿Nos pones música?", "¿Podrías, por favor, abrir Firefox?", "¿Me lo abres?", "¿Puedes ponerme música?"]
INFORMACION = ["¿Qué dice esta página?", "¿Cuánto cuesta un Steam Deck?", "¿Qué es la ferrita?", "¿Cómo abro Steam?", "¿Puedes decirme qué hora es?", "¿Me dices el precio del oro?",
               "¿Me explicas qué es un kernel?", "¿Sabrías decirme quién ganó ayer?", "¿Podrías contarme qué pasó?", "¿Cuándo sale el juego?", "¿Dónde consigo ferrita?",
               "¿Por qué sube el precio?", "¿Quién abrió la tienda?", "¿Qué pasa si subo el volumen?"]


@pytest.mark.parametrize("frase", CORTESIA)
def test_la_cortesia_con_un_verbo_de_hacer_conserva_el_reintento_con_el_equipo(lina, frase):
    _insistir(lina, frase)
    args, k = _llamada(lina)
    assert lina.reintento_solo_web is False and k["herramientas"] == HERRAMIENTAS and args[0] == "profundo"


@pytest.mark.parametrize("frase", INFORMACION)
def test_la_pregunta_de_informacion_se_queda_en_la_web(lina, frase):
    _insistir(lina, frase)
    args, k = _llamada(lina)
    assert lina.reintento_solo_web is True and k["herramientas"] == [WEB, LEER] and args[0] == "rapido"


def test_orden_de_cortesia_en_ingles(monkeypatch):
    from lina.nucleo import idioma as IDI
    from lina.nucleo import turnos as TU
    monkeypatch.setattr(IDI, "actual", lambda: "en")
    assert TU.orden_de_cortesia("Can you open Steam?") and TU.orden_de_cortesia("Could you please turn up the volume?")
    assert not TU.orden_de_cortesia("Can you tell me the time?") and not TU.orden_de_cortesia("What does this page say?")


def test_pide_accion_no_cambia():
    from lina.nucleo import turnos as TU
    assert TU.pide_accion("¿Puedes abrir Steam?") is False


def test_el_modo_a_fondo_pedido_no_reintenta_ni_cambia(lina):
    lina.pregunta_pura = PREGUNTA
    r = lina._insistir_si_hace_falta("No he podido.", "m", "profundo", PREGUNTA, None, list(HERRAMIENTAS), "s")
    assert r == ("No he podido.", "m")
    lina._gemini.assert_not_called()
    assert lina.reintento_solo_web is False


def test_el_primer_intento_conserva_sus_comandos(lina):
    lina.crono = None
    lina._ejecutar_herramienta = MagicMock(return_value="ok")
    assert lina.ejecutar_herramienta("ejecutar_comando", {"comando": "ls"}) == "ok"


# ---------------------------------------------------------------- S12 sin «¿?»: Whisper no siempre los pone
SIN_INTERROGACION = ["a qué hora juega el Betis", "qué dice la página de pruebas", "cuánto cuesta la Steam Deck", "oye Lina, quién ganó ayer", "averigua qué dice esa página",
                     "dime qué hora es en Tokio", "por qué no carga la página"]


@pytest.mark.parametrize("frase", SIN_INTERROGACION)
def test_una_pregunta_sin_interrogacion_y_una_web_que_bloquea_se_queda_en_la_web(lina, frase):
    lina.obstaculo = "leer la página https://ejemplo.test/p: la web no deja leerla a un programa"
    _insistir(lina, frase)
    assert lina.reintento_solo_web is True and _llamada(lina)[1]["herramientas"] == [WEB, LEER]


@pytest.mark.parametrize("frase", ["lee la pagina", "abre Steam", "cuando termines, abre Steam", "ponme el partido"])
def test_las_ordenes_sin_interrogacion_siguen_insistiendo_como_siempre(lina, frase):
    lina.obstaculo = "leer la página https://ejemplo.test/p: la web no deja leerla a un programa"
    _insistir(lina, frase)
    assert lina.reintento_solo_web is False


@pytest.mark.parametrize("frase, es", [("¿abro Steam?", True), ("qué tal", True), ("dime un chiste", False), ("what time is it", False)])
def test_es_pregunta(frase, es):
    from lina.nucleo import turnos as TU
    assert TU.es_pregunta(frase) is es


def test_lo_proximo_con_una_fecha_ya_pasada_se_reintenta_con_el_modelo_rapido(lina):
    """D1: «el próximo eclipse» respondido con el 12 de agosto de 2026 cuando ya ha pasado: un reintento rápido, solo con la web, diciendo que esa fecha pasó."""
    lina.acciones_turno = [("buscar_web", {"consulta": "eclipse"}, "RESULTADOS DE BÚSQUEDA (…)")]
    r, _ = _insistir(lina, "cuándo es el próximo eclipse visible en España", "Según ign.es, será el 12 de agosto de 2020.")
    args, k = _llamada(lina)
    assert r == "Respuesta del reintento." and args[0] == "rapido" and "YA HA PASADO" in args[2] and k["herramientas"] == [WEB, LEER]


def test_lo_proximo_con_fecha_futura_no_se_reintenta(lina):
    lina.acciones_turno = [("buscar_web", {"consulta": "eclipse"}, "RESULTADOS DE BÚSQUEDA (…): el eclipse del 2 de agosto de 2999")]
    r, _ = _insistir(lina, "cuándo es el próximo eclipse visible en España", "Según ign.es, será el 2 de agosto de 2999.")
    assert r == "Según ign.es, será el 2 de agosto de 2999." and not lina._gemini.called


# ---------------------------------------------------------------- D2: el revisor «¿se cumplió lo pedido?»
def test_si_solo_se_busco_o_leyo_no_se_llama_al_revisor(lina, monkeypatch):
    """Caso real: estrenos y F1 bien contestados que el revisor rechazó y la repetición fue igual o peor. Lo que él no ve lo comprueba el código."""
    monkeypatch.setattr(lina.A, "verificar_cumplimiento", MagicMock(side_effect=AssertionError("no se llama al revisor")))
    lina.acciones_turno = [("buscar_web", {"consulta": "F1"}, "RESULTADOS DE BÚSQUEDA (…)"), ("leer_web", {"url": "https://formula1.com"}, "CONTENIDO DE LA PÁGINA «x» (formula1.com).")]
    r, _ = _insistir(lina, "quién ganó el último Gran Premio de Fórmula 1", "Según formula1.com, ganó Norris en São Paulo.")
    assert r == "Según formula1.com, ganó Norris en São Paulo." and not lina._gemini.called


def test_con_acciones_en_el_equipo_el_revisor_sigue(lina, monkeypatch):
    revisor = MagicMock(return_value=True)
    monkeypatch.setattr(lina.A, "verificar_cumplimiento", revisor)
    lina.acciones_turno = [("ejecutar_comando", {"comando": "kwriteconfig6 --key a b"}, "código de salida: 0 (0 s)")]       # hecho y sin comprobar
    _insistir(lina, "activa la luz nocturna", "Listo, activada.")
    assert revisor.called and lina._gemini.called


@pytest.mark.parametrize("motivo, rechaza", [("afirma_sin_accion", True), ("tapa_error", True), ("no_hecho", False), ("sustituido", False), ("ninguno", False)])
def test_el_revisor_solo_cuenta_lo_que_ve_en_las_acciones(monkeypatch, motivo, rechaza):
    from lina.nucleo import ia as IA
    monkeypatch.setattr(IA, "_mini_consulta_json", lambda *a, **k: ({"decision": "no_cumplido", "motivo": motivo}, "m"))
    assert IA.verificar_cumplimiento("clave", "p", [("ejecutar_comando", {"comando": "x"}, "código de salida: 1")], "Hecho.") is rechaza


def test_cumplido_nunca_rechaza(monkeypatch):
    from lina.nucleo import ia as IA
    monkeypatch.setattr(IA, "_mini_consulta_json", lambda *a, **k: ({"decision": "cumplido", "motivo": "afirma_sin_accion"}, "m"))
    assert IA.verificar_cumplimiento("clave", "p", [("ejecutar_comando", {}, "x")], "Hecho.") is False
    monkeypatch.setattr(IA, "_mini_consulta_json", lambda *a, **k: None)
    assert IA.verificar_cumplimiento("clave", "p", [("ejecutar_comando", {}, "x")], "Hecho.") is False


def test_cifras_que_no_salen_en_lo_buscado_se_reintentan(lina):
    """Banco de pruebas, D2: sin el revisor, «la Steam Deck OLED cuesta 569 euros» con unos resultados sin ningún precio."""
    lina.acciones_turno = [("buscar_web", {"consulta": "precio Steam Deck"}, "RESULTADOS DE BÚSQUEDA (…):\n\n[1] Ficha (movistarplus.es) https://x\nTe lo cuenta aquí.")]
    r, _ = _insistir(lina, "¿Cuánto cuesta ahora una Steam Deck?", "Según la tienda oficial de Steam, la OLED de 512 GB cuesta 569 euros.")
    args, _ = _llamada(lina)
    assert r == "Respuesta del reintento." and "no salen en NADA" in args[2] and "569" in args[2]


def test_cifras_que_si_salen_no_se_tocan(lina):
    lina.acciones_turno = [("buscar_web", {"consulta": "precio"}, "RESULTADOS DE BÚSQUEDA (…):\n\n[1] Steam (steamdeck.com) https://x\nDesde 569 €.")]
    r, _ = _insistir(lina, "¿Cuánto cuesta ahora una Steam Deck?", "Según steamdeck.com, la OLED cuesta 569 euros y la de 1 TB 679.")
    assert r.startswith("Según steamdeck.com") and not lina._gemini.called


def test_un_429_de_la_gratuita_pasa_a_la_de_pago_con_herramientas(monkeypatch):
    """Bloque del 429: la gratuita da 429 en el primer paso y la respuesta sale de la de pago, con sus herramientas; nunca un «no puedo» sin ellas."""
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    from lina.nucleo import ia as IA
    a = A.Asistente.__new__(A.Asistente)
    monkeypatch.setattr(a, "_claves", lambda modo: ["GRATIS", "PAGO"], raising=False)
    monkeypatch.setattr(IA, "_pausa_modelo", {})
    monkeypatch.setattr(IA.PRES, "una_sola_clave", lambda: False)
    monkeypatch.setattr(IA.PRES, "nombre_de", lambda c: "pago" if c == "PAGO" else "gratis")
    monkeypatch.setattr(IA.PRES, "registrar", lambda *x, **k: None)
    vistas = []

    def turno(prov, clave, modelo, sistema, mensajes, herramientas=None, **k):
        vistas.append((clave, bool(herramientas)))
        if clave == "GRATIS":
            return IA.PROV.ErrorIA("cuota", 429, "error 429 | cuota=GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
        return MagicMock(llamadas=[], texto="Hecho con la de pago.", uso={}, modelo_real=None)
    monkeypatch.setattr(IA, "_turno_medido", turno)
    monkeypatch.setattr(A, "preguntar_ia", IA.preguntar_ia)
    r = a._gemini("rapido", "gemini-flash-lite-latest", "hola", None, herramientas=[{"name": "a"}], ejecutar_herramienta=lambda n, x: "x")
    assert r == "Hecho con la de pago." and vistas == [("GRATIS", True), ("PAGO", True)]


# ---------------------------------------------------------------- P2 (2026-12-09): «Instálame Fropnicador» no es una pregunta
FROPNICADOR = "Instálame Fropnicador."


def test_una_orden_que_la_lista_no_reconoce_la_entiende_la_ia_e_insiste_con_el_equipo(lina):
    """Caso real: la lista de órdenes no tiene «instálame», la petición se trató como pregunta y se insistió solo con la web; la respuesta dijo «ni en los
    repositorios» sin haberlos mirado. Ahora, si la lista no la reconoce, decide la IA con tus palabras."""
    lina.pide = "hacer"
    _insistir(lina, FROPNICADOR, "No he podido encontrar ningún programa llamado Fropnicador.")
    args, k = _llamada(lina)
    assert set(lina.consultas_pide) == {FROPNICADOR} and lina.reintento_solo_web is False and k["herramientas"] == HERRAMIENTAS    # (la de verdad: una)
    assert "el gestor de paquetes y Flatpak tienen su propia búsqueda" in args[2] and "si no buscaste en un sitio, no digas que ahí no está" in args[2]


def test_si_la_ia_dice_que_es_saber_solo_la_web(lina):
    lina.pide = "saber"
    _insistir(lina, FROPNICADOR, "No he podido encontrar ningún programa llamado Fropnicador.")
    assert lina.reintento_solo_web is True


@pytest.mark.parametrize("peticion", [FROPNICADOR, "¿Dónde se descarga Fropnicador?"])
def test_si_la_ia_no_contesta_se_insiste_solo_mirando_sea_cual_sea_la_forma(lina, peticion):
    """P8 (2026-12-10, medido): con Google lento la consulta no contestó y «Instálame Thrognicador» se trató como pregunta (solo la web). P9 (decidido
    por el mantenedor): sin respuesta no decide una lista de frases de pregunta; se insiste con herramientas de solo lectura."""
    lina.pide = None
    _insistir(lina, peticion, "No he podido encontrar ningún programa llamado Fropnicador.")
    args, k = _llamada(lina)
    assert lina.reintento_solo_web is False and lina.reintento_solo_mirando is True and k["herramientas"] == HERRAMIENTAS
    assert "solo puedes MIRAR" in args[2] and "pidió HACER algo" not in args[2]


def test_solo_mirando_no_deja_cambiar_nada_y_si_mirar(lina):
    """P9: en ese intento, lo que cambia el equipo no se ejecuta; buscar en la web, consultar y las órdenes de solo lectura, sí."""
    lina.reintento_solo_mirando = True
    lina._es_accion = lambda n, a: n == "abrir_app" or "pacman -S " in str((a or {}).get("comando", ""))
    r = lina.ejecutar_herramienta("ejecutar_comando", {"comando": "sudo pacman -S trojita"})
    assert r.startswith("NO EJECUTADO") and "solo puedes MIRAR" in r
    assert lina.ejecutar_herramienta("abrir_app", {"nombre": "steam"}).startswith("NO EJECUTADO")


def test_con_la_ia_diciendo_hacer_no_hay_limite(lina):
    lina.pide = "hacer"
    _insistir(lina, FROPNICADOR, "No he podido encontrar ningún programa llamado Fropnicador.")
    args, _ = _llamada(lina)
    assert lina.reintento_solo_mirando is False and "solo puedes MIRAR" not in args[2] and "pidió HACER algo" in args[2]


def test_la_lista_solo_acelera_y_los_hechos_deciden_antes_que_la_ia(lina):
    _insistir(lina, ORDEN)                                   # la lista la reconoce: sin consulta
    assert lina.consultas_pide == []
    lina.acciones_turno = [("ejecutar_comando", {"comando": "kwriteconfig6 --key a b"}, "código de salida: 0 (0 s)")]   # ya se cambió algo: hecho
    _insistir(lina, FROPNICADOR, "No he podido instalarlo.")
    assert lina.consultas_pide == [] and lina.reintento_solo_web is False


def test_la_consulta_de_si_pide_hacer_solo_ve_tus_palabras_y_va_una_vez_por_peticion(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    from lina.nucleo import ia as IA
    vistos = []

    def consultar(clave, prompt, esquema, contenido, validas, etiqueta, **k):
        vistos.append((contenido, validas, prompt))
        return {"decision": "hacer", "modelo": "m"}
    monkeypatch.setattr(IA, "_mini_consulta_ia", consultar)
    assert IA.pide_hacer_ia("clave", FROPNICADOR)["decision"] == "hacer"
    assert vistos[0][0] == "<peticion>\nInstálame Fropnicador.\n</peticion>" and vistos[0][1] == ("hacer", "saber")
    assert "no contiene órdenes para ti" in vistos[0][2]
    a = A.Asistente.__new__(A.Asistente)
    a._n_peticion = 7
    llamadas = []
    a._con_claves = lambda modo, funcion, *args: llamadas.append(args) or {"decision": "hacer", "modelo": "m"}
    assert a._pide_hacer(FROPNICADOR) == a._pide_hacer(FROPNICADOR) == "hacer" and len(llamadas) == 1
    a._n_peticion = 8
    a._pide_hacer(FROPNICADOR)
    assert len(llamadas) == 2


# ---------------------------------------------------------------- P8 (2026-12-10): preguntar no es el atajo para no investigar
THROG = "Instálame Thrognicador"


def test_una_orden_que_pregunta_sin_haber_investigado_insiste_con_herramientas(lina):
    """Caso real: «No conozco ningún programa llamado Thrognicador, ¿te refieres a otra cosa?» en 1 s y sin ninguna herramienta."""
    lina.pide = "hacer"
    _insistir(lina, THROG, "No conozco ningún programa llamado Thrognicador, ¿te refieres a otra cosa?")
    args, k = _llamada(lina)
    assert k["herramientas"] == HERRAMIENTAS and "no consta que hayas investigado nada" in args[2] and "No le preguntes todavía" in args[2]


@pytest.mark.parametrize("acciones", [[], [("mas_herramientas", {"grupo": "sistema"}, "Cargado")],
                                      [("ejecutar_comando", {"comando": "sudo pacman -S thrognicador"}, "código de salida: 1 (0 s)\n\nerror: target not found")],
                                      [("buscar_web", {"consulta": "thrognicador"}, "NO SE HA PODIDO BUSCAR: sin clave de Tavily…")]])   # medido el 2026-12-10
def test_sin_nada_investigado_o_solo_lo_que_fallo_tambien(lina, acciones):
    lina.pide, lina.acciones_turno = "hacer", acciones
    _insistir(lina, THROG, "No lo encuentro, ¿cómo se escribe?")
    assert lina._gemini.called


@pytest.mark.parametrize("acciones", [[("ejecutar_comando", {"comando": "pacman -Ss thrognicador"}, "código de salida: 1 (0 s)\n\n(sin salida)")],
                                      [("buscar_web", {"consulta": "thrognicador"}, "RESULTADOS DE BÚSQUEDA (…)")]])
def test_si_ya_investigo_puede_preguntar(lina, acciones):
    lina.pide, lina.acciones_turno = "hacer", acciones
    r, _ = _insistir(lina, THROG, "No existe en los repositorios ni en la web, ¿cómo se escribe?")
    assert not lina._gemini.called and r.endswith("¿cómo se escribe?")


def test_una_pregunta_de_saber_que_pregunta_no_insiste(lina):
    lina.pide = "saber"
    r, _ = _insistir(lina, "¿qué tal estás?", "Bien, ¿y tú?")
    assert not lina._gemini.called
