# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V17 (2026-12-13, caso real del mantenedor): hablando con otra persona en la habitación, el manos libres saltaba y actuaba. (1) Tras «No le he
entendido, ¿puede repetirlo?» se reabría la ventana de seguimiento sin nombre y se encadenaba; (2) lo que entraba por ella se ejecutaba con todos los
poderes («Un pasito» → `lina musica poner`; «Llamar a Manuel aquí. Deja de escucharme» → un recordatorio); (3) falsos «Oye Lina» con la orden en la
misma frase («Oye Lina, ooon»); (4) no había pausa del manos libres por voz. Ahora: la ventana solo se abre si Lina espera tu respuesta; lo oído sin el
nombre, o con nombre y orden juntos, pasa antes por «¿se dirige a Lina?» (lo entiende la IA; si no, silencio); sin el nombre solo se contesta, se
responde a lo que Lina preguntó o se controla lo básico; y hay pausa («no me escuches un rato», `lina manos-libres pausa`). Sin micrófono, sin red ni IA."""
import sys
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import declaraciones as D
from lina.nucleo import grupos as G
from lina.nucleo import ia as IA
from lina.voz import manos_libres as ML

for _m in ("sounddevice", "faster_whisper"):
    sys.modules.setdefault(_m, MagicMock())
from lina.nucleo import asistente as A  # noqa: E402


@pytest.fixture(autouse=True)
def pausa(tmp_path, monkeypatch):
    monkeypatch.setattr(ML, "ARCHIVO_PAUSA", tmp_path / "pausa.json")
    ML._ultima_mirada[0] = 0.0
    yield tmp_path / "pausa.json"
    ML._ultima_mirada[0] = 0.0


# ---------------------------------------------------------------- el manos libres
class Lina:
    estado = "esperando"
    interrumpiendo = False
    modo_privado = False
    espera_respuesta = False
    origen_voz_libre = True

    def __init__(self):
        self.ordenes = []

    def atender_manos_libres(self, texto):
        self.ordenes.append((texto, getattr(self, "via_manos_libres", "nombre")))
        return True

    def en_juego(self):
        return False


def oyente(tmp_path, frases):
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\n")
    t = {"ahora": 0.0}
    a = Lina()
    ml = ML.ManosLibres(a, lambda audio: frases.pop(0), log=lambda m: None, pitido=lambda f: None, reloj=lambda: t["ahora"], cfg=ML.Config(ruta=ruta),
                        pactl=lambda *x, **k: "")
    ml._suena_algo = lambda: False
    ml._sonido_en_espera_de_orden = lambda: None
    ml._inventado = lambda texto, audio: False
    return ml, a, t


AUDIO = np.zeros(16000, np.float32)


def test_cada_orden_dice_como_llego(tmp_path):
    ml, a, t = oyente(tmp_path, ["Oye Lina, pon música de Queen", "Oye Lina", "pon música"])
    ml.tratar_frase(AUDIO)
    ml.tratar_frase(AUDIO)
    ml.tratar_frase(AUDIO)
    assert a.ordenes == [("pon música de Queen", "nombre_y_orden"), ("pon música", "nombre")]


def test_la_ventana_solo_se_abre_si_lina_espera_respuesta(tmp_path):
    ml, a, t = oyente(tmp_path, ["un pasito para allá", "la de Queen por favor"])
    t["ahora"] = 100.0                                          # (con el reloj a 0, «ahora <= seguimiento_hasta» sería cierto sin ventana)
    a.estado = "hablando"
    ml._seguir_estado()
    a.estado = "esperando"
    ml._seguir_estado()                                         # respondió sin preguntar nada (o «no te he entendido»): no hay ventana
    ml.tratar_frase(AUDIO)
    assert a.ordenes == []
    a.espera_respuesta, a.estado = True, "hablando"
    ml._seguir_estado()
    a.estado = "esperando"
    ml._seguir_estado()
    ml.tratar_frase(AUDIO)
    assert a.ordenes == [("la de Queen por favor", "seguimiento")]


def test_en_pausa_un_nombre_suelto_no_basta_y_con_orden_decide_el_asistente(tmp_path, pausa):
    """Una conversación que la nombra no levanta la pausa: el nombre suelto no hace nada; con una orden, se le pregunta al asistente (vía «en_pausa»)."""
    ml, a, t = oyente(tmp_path, ["pon música de Queen", "Oye Lina", "Oye Lina, pon música de Queen"])
    ML.pausar(10)
    ml.tratar_frase(AUDIO)
    ml.tratar_frase(AUDIO)
    assert a.ordenes == [] and ml.modo is None and ML.pausa_activa(pausa) is not None
    ml.tratar_frase(AUDIO)
    assert a.ordenes == [("pon música de Queen", "en_pausa")] and ML.pausa_activa(pausa) is not None     # la quita el asistente si va para Lina


def test_la_pausa_dura_30_min_por_defecto_entre_1_min_y_24_h_y_caduca(pausa):
    assert ML.pausar(None, archivo=pausa, ahora=1000) == 30 and ML.pausa_activa(pausa, ahora=1000 + 29 * 60) is not None
    assert ML.pausa_activa(pausa, ahora=1000 + 31 * 60) is None and not pausa.exists()          # ya pasó: se borra
    assert ML.pausar(0, archivo=pausa) == 30 and ML.pausar(99999, archivo=pausa) == 24 * 60 and ML.pausar("90", archivo=pausa) == 90
    assert ML.reanudar(pausa) is True and ML.reanudar(pausa) is False


def test_el_comando_pausa_y_reanuda(pausa, capsys):
    assert ML._cli_pausa(["pausa", "45"]) == 0 and ML.pausa_activa(pausa) is not None and "45 minutos" in capsys.readouterr().out
    assert ML._cli_pausa(["reanudar"]) == 0 and ML.pausa_activa(pausa) is None


# ---------------------------------------------------------------- el asistente
@pytest.fixture
def lina(monkeypatch):
    a = A.Asistente.__new__(A.Asistente)
    a.historial = [{"rol": "user", "texto": "pon algo"}, {"rol": "model", "texto": "¿Qué canción quieres?"}]
    a.ejecutor = MagicMock(pendientes=[])
    a.atendidas = []
    a._atender = lambda texto, inicio, crono, nota, prof, origen: a.atendidas.append((texto, origen))
    a.consultas = []
    a.respuesta_ia = None

    def con_claves(modo, funcion, *args, presupuesto=None):
        a.consultas.append((funcion, args))
        return {"decision": a.respuesta_ia, "modelo": "m"} if a.respuesta_ia else None
    a._con_claves = con_claves
    monkeypatch.setattr(A.AJ, "actuales", lambda log=None: MagicMock(get=lambda s, k: True))
    return a


@pytest.mark.parametrize("decision", ["conversacion", "no_se_entiende", None])
def test_sin_nombre_si_no_va_para_lina_silencio(lina, decision):
    lina.respuesta_ia = decision
    lina._atender_si_va_para_mi("Un pasito", 0, "seguimiento")
    assert lina.atendidas == [] and lina.consultas[0][0] is A.IA_VA_PARA_LINA
    assert lina.consultas[0][1] == ("Un pasito", "¿Qué canción quieres?")          # ve la frase y lo último que dijo Lina


@pytest.mark.parametrize("decision, origen", [("responde", A.ORIGEN_VOZ_LIBRE), ("pide", A.ORIGEN_SIN_NOMBRE)])
def test_sin_nombre_contestar_a_lina_va_como_siempre_y_pedir_algo_nuevo_con_menos_poderes(lina, decision, origen):
    lina.respuesta_ia = decision
    lina._atender_si_va_para_mi("la de Queen", 0, "seguimiento")
    assert lina.atendidas == [("la de Queen", origen)]


@pytest.mark.parametrize("decision, atiende", [("conversacion", False), ("no_se_entiende", False), (None, False), ("pide", True)])
def test_con_nombre_y_orden_juntos_tambien_se_pregunta(lina, decision, atiende):
    """«Oye Lina, ooon»: silencio. Si la IA no contesta (con su respaldo de claves), también silencio (decisión del mantenedor, 2026-12-13)."""
    lina.respuesta_ia = decision
    lina._atender_si_va_para_mi("yo me quedaría donde mi mamá", 0, "nombre_y_orden")
    assert bool(lina.atendidas) is atiende and (not atiende or lina.atendidas[0][1] == A.ORIGEN_VOZ_LIBRE)


def test_lo_que_el_codigo_ya_reconoce_no_espera_a_la_consulta(lina):
    lina._atender_si_va_para_mi("baja el volumen", 0, "nombre_y_orden")
    lina._atender_si_va_para_mi("baja el volumen", 0, "seguimiento")              # control básico: vale sin nombre
    assert lina.consultas == [] and lina.atendidas == [("baja el volumen", A.ORIGEN_VOZ_LIBRE), ("baja el volumen", A.ORIGEN_SIN_NOMBRE)]


def test_espera_respuesta_por_hechos_y_por_la_ia(lina):
    lina.ejecutor.pendientes = ["algo"]
    assert lina._espera_respuesta(0) is True and lina.consultas == []          # algo pendiente de tu «sí»
    lina.ejecutor.pendientes = []
    lina.historial.append({"rol": "model", "texto": "Hecho."})
    assert lina._espera_respuesta(2) is False and lina.consultas == []         # sin pregunta: ni se consulta
    lina.historial.append({"rol": "model", "texto": "No le he entendido, ¿puede repetirlo?"})
    lina.respuesta_ia = "repetir"
    assert lina._espera_respuesta(3) is False and lina.consultas[-1][0] is A.IA_ESPERA
    lina.respuesta_ia = "pregunta"
    assert lina._espera_respuesta(3) is True
    lina.respuesta_ia = None
    assert lina._espera_respuesta(3) is False                                   # sin respuesta de la IA, no


@pytest.fixture
def herramientas(monkeypatch):
    a = A.Asistente.__new__(A.Asistente)
    a.sin_nombre = True
    a.fuente_cerrada = a.reintento_solo_web = a.reintento_solo_mirando = False
    a._es_accion = lambda n, args: n not in A.Asistente.SOLO_CONSULTA
    return a


@pytest.mark.parametrize("nombre, args", [("ejecutar_comando", {"comando": 'lina musica poner "Un pasito"'}), ("recordatorios", {"accion": "crear"}),
                                          ("abrir_app", {"nombre": "steam"})])
def test_sin_nombre_lo_que_tiene_efecto_pide_el_nombre(herramientas, nombre, args):
    r = herramientas.ejecutar_herramienta(nombre, args)
    assert r.startswith("NO EJECUTADO") and "tu nombre" in r


def test_sin_nombre_vale_contestar_buscar_y_el_control_basico():
    assert {"buscar_web", "leer_web", "sobre_mi"} <= A.Asistente.SOLO_CONSULTA
    assert {"parar", "audio", "pausar_manos_libres"} == A.PERMITIDAS_SIN_NOMBRE and A.CONTROL_SIN_NOMBRE == {"volumen", "silencio", "reproduccion"}
    assert A._origen_valido(A.ORIGEN_SIN_NOMBRE) == A.ORIGEN_SIN_NOMBRE and A._origen_valido("otro") == A.ORIGEN_VOZ_LIBRE


def test_sin_nombre_abrir_un_programa_no_va_por_ordenes_directas(monkeypatch):
    a = A.Asistente.__new__(A.Asistente)
    a.sin_nombre = True
    a.ejecutor = MagicMock(pendientes=[])
    monkeypatch.setattr(A.AJ, "actuales", lambda log=None: MagicMock(get=lambda s, k: True))
    a._ejecutar_directa = MagicMock(side_effect=AssertionError("no debe ejecutarse"))
    assert a._intentar_directa("abre Firefox", MagicMock()) is None


def test_la_herramienta_de_pausa(pausa):
    a = A.Asistente.__new__(A.Asistente)
    r = a._h_pausar_manos_libres("pausar_manos_libres", {"accion": "pausar", "minutos": 60})
    assert "60 minutos" in r and ML.pausa_activa(pausa) is not None
    assert a._h_pausar_manos_libres("pausar_manos_libres", {"accion": "reanudar"}).startswith("Hecho") and ML.pausa_activa(pausa) is None
    assert "pausar_manos_libres" in G.NUCLEO and any(d["name"] == "pausar_manos_libres" for d in D.DECLARACIONES)
    assert A.Asistente._HERRAMIENTAS["pausar_manos_libres"] is A.Asistente._h_pausar_manos_libres


def test_las_consultas_dejan_la_duda_del_lado_del_silencio():
    assert IA.DECISIONES_VA_PARA_LINA == ("responde", "pide", "conversacion", "no_se_entiende") and "Ante la duda, conversacion" in IA.PROMPT_VA_PARA_LINA
    assert IA.DECISIONES_ESPERA == ("pregunta", "repetir", "no") and "cortesía" in IA.PROMPT_ESPERA


def test_la_consulta_va_sin_tope_de_tiempo_para_probar_la_otra_clave(lina):
    vistos = []
    lina._con_claves = lambda modo, funcion, *args, presupuesto=None: vistos.append((modo, presupuesto)) or None
    lina._atender_si_va_para_mi("ooon", 0, "nombre_y_orden")
    assert vistos == [("mini", None)] and lina.atendidas == []


@pytest.mark.parametrize("decision, quita", [("pide", True), ("responde", True), ("conversacion", False), ("no_se_entiende", False), (None, False)])
def test_en_pausa_solo_la_quita_una_orden_para_lina(lina, pausa, decision, quita):
    ML.pausar(10)
    lina.respuesta_ia = decision
    lina._atender_si_va_para_mi("pon música de Queen", 0, "en_pausa")
    assert (ML.pausa_activa(pausa) is None) is quita and bool(lina.atendidas) is quita


def test_en_pausa_ni_las_ordenes_directas_se_saltan_la_consulta(lina, pausa):
    ML.pausar(10)
    lina.respuesta_ia = "conversacion"
    lina._atender_si_va_para_mi("baja el volumen", 0, "en_pausa")
    assert lina.consultas and lina.atendidas == [] and ML.pausa_activa(pausa) is not None


def test_reanudar_justo_tras_quitarla_con_el_nombre_no_dice_que_no_estaba(pausa):
    a = A.Asistente.__new__(A.Asistente)
    a.pausa_recien_quitada = True
    assert a._h_pausar_manos_libres("pausar_manos_libres", {"accion": "reanudar"}).startswith("Hecho")


def test_sin_nombre_lo_que_tiene_efecto_no_insiste_y_pide_el_nombre_en_una_frase(herramientas, monkeypatch):
    """Caso de la medida: «No lo he hecho: no he llegado a hacer nada» sonaba a fallo. Ahora, por el hecho de que se rechazó por el nombre, una frase."""
    herramientas.ejecutar_herramienta("recordatorios", {"accion": "crear"})
    assert herramientas.falta_el_nombre is True
    herramientas.manos_libres = None
    texto = herramientas.asegurar_honestidad_final("No lo he hecho: no he llegado a hacer nada.")
    assert texto == "Para eso, dímelo con mi nombre: «Oye Lina, …»."
    herramientas.fuente_cerrada = False
    herramientas.pedir_profundo = herramientas.obstaculo = ""
    herramientas._cerrar_receta_interfaz = lambda ok: None
    assert herramientas._insistir_si_hace_falta("x", "m", "rapido", "p", None, [], "s") == ("x", "m")


# ---------------------------------------------------------------- 2026-12-14: tras el pitido, sin consulta
def test_tras_el_pitido_la_orden_va_directa_sin_consulta(lina):
    """«Oye Lina» → pitido → orden: haber esperado el pitido es la señal de que la llamas a propósito (decisión del mantenedor, 2026-12-14)."""
    lina._con_claves = MagicMock(side_effect=AssertionError("tras el pitido no hay consulta"))
    funcion, *args = lina._destino_manos_libres("un pasito", 0, "nombre")
    assert funcion == lina._atender and args[-1] == A.ORIGEN_VOZ_LIBRE
    funcion(*args)
    assert lina.atendidas == [("un pasito", A.ORIGEN_VOZ_LIBRE)]


@pytest.mark.parametrize("via", ["seguimiento", "nombre_y_orden", "en_pausa"])
def test_solo_sin_nombre_con_nombre_y_orden_juntos_o_en_pausa_hay_consulta(lina, via):
    assert lina._destino_manos_libres("pon música", 0, via)[0] == lina._atender_si_va_para_mi
    assert A.VIAS_CON_CONSULTA == {"seguimiento", "nombre_y_orden", "en_pausa"}


def test_tras_el_pitido_una_frase_sin_sentido_va_a_lina_sin_consulta(tmp_path):
    """Se atiende como cualquier orden suya (la IA la juzga con sus redes de siempre); el manos libres no la filtra por las palabras."""
    ml, a, t = oyente(tmp_path, ["Oye Lina", "zapita zapita zapita"])
    ml.tratar_frase(AUDIO)
    ml.tratar_frase(AUDIO)
    assert a.ordenes == [("zapita zapita zapita", "nombre")]


def test_en_pausa_un_nombre_suelto_ni_pita_ni_espera_orden(tmp_path, pausa):
    """En la pausa no hay pitido: el camino «Oye Lina» → pitido → orden no existe. Para salir: nombre y orden juntos (con la consulta), «reanuda»
    con el atajo, `lina manos-libres reanudar` o que pase el tiempo."""
    pitidos = []
    ml, a, t = oyente(tmp_path, ["Oye Lina", "pon música"])
    ml.pitido = pitidos.append
    ML.pausar(10)
    ml.tratar_frase(AUDIO)
    ml.tratar_frase(AUDIO)
    assert pitidos == [] and ml.modo is None and a.ordenes == [] and ML.pausa_activa(pausa) is not None
