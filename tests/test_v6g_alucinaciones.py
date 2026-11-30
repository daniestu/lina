# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6: que el manos libres no tome por orden lo que Whisper se inventa con ruido o música, decidido por el sonido y por lo que dice el propio Whisper,
nunca por una lista de frases: (a) los segmentos que Whisper da por poco fiables, (b) el eco de la pista que se le dio, (c) donde no hace falta el
nombre, un trozo sin voz humana. La pista ligera. Las ventanas mudas y las devoluciones antes de tiempo del banco en vivo. Y la columna «la entendería
Lina» (sin IA de verdad: un juez simulado). Sin micrófono, sin Whisper, sin el modelo de verdad y sin red."""
import json
from contextlib import contextmanager
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import ajustes as AJ
from lina.nucleo import probar_oye as PO
from lina.nucleo import probar_oye_ia as PIA
from lina.voz import manos_libres as ML

F, B = ML.FRECUENCIA, ML.BLOQUE
PISTA = "Oye Lina. Escucha Lina. MangoHud, GE-Proton, Ponme, navegador. Nueva conversación. Olvida lo anterior."


def voz(seg, nivel=0.1):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def musica(seg, nivel=0.1):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * 523 * t)).astype(np.float32)


class Detector:
    """Silero simulado: «voz» es el tono de 220 Hz; la «música» (523 Hz), no."""
    def reiniciar(self):
        pass

    def prob(self, bloque):
        if np.sqrt(np.mean(bloque ** 2)) < 0.002:
            return 0.02
        e = np.abs(np.fft.rfft(bloque))
        f = np.fft.rfftfreq(len(bloque), 1 / F)
        return 0.95 if e[(f > 150) & (f < 300)].sum() > e[(f > 450) & (f < 600)].sum() else 0.05


class Segmento:
    def __init__(self, text, no_speech_prob=0.05, avg_logprob=-0.3, compression_ratio=1.3):
        self.text, self.no_speech_prob, self.avg_logprob, self.compression_ratio = text, no_speech_prob, avg_logprob, compression_ratio


# ---------------------------------------------------------------- (a) lo que el propio Whisper da por poco fiable
def test_los_segmentos_poco_fiables_se_quitan():
    vistos = []
    segs = [Segmento(" Oye Lina,"), Segmento(" Olvida lo anterior.", no_speech_prob=0.8, avg_logprob=-1.4), Segmento(" ja ja ja ja", compression_ratio=3.1)]
    assert ML.texto_de_segmentos(segs, True, vistos.append) == "Oye Lina," and vistos == ["confianza", "confianza"]
    assert ML.texto_de_segmentos(segs, False) == "Oye Lina,  Olvida lo anterior.  ja ja ja ja"
    assert not ML.poco_fiable(Segmento("x", no_speech_prob=0.8, avg_logprob=-0.4))          # cree que no hay voz, pero el texto le sale seguro
    assert not ML.poco_fiable(Segmento("x", no_speech_prob=0.2, avg_logprob=-1.5))          # poco seguro, pero cree que hay voz


# ---------------------------------------------------------------- (b) el eco de la pista
@pytest.mark.parametrize("texto, eco", [("Olvida lo anterior.", True), ("Nueva conversación", True), ("lo anterior", True), ("MangoHud", True),
                                        ("Olvida.", False), ("baja el volumen", False), ("abre MangoHud", False), ("pon música", False)])
def test_el_eco_se_mira_contra_la_pista_que_se_le_dio(texto, eco):
    assert ML.es_eco_de_pista(texto, PISTA) is eco


def test_sin_pista_no_hay_eco():
    assert not ML.es_eco_de_pista("Olvida lo anterior", "") and not ML.es_eco_de_pista("", PISTA)


def test_la_pista_ligera_lleva_solo_el_nombre():
    o = ML.opciones_whisper("lina", "vocabulario, Nueva conversación.", 200, ligera=True)
    assert o["initial_prompt"] == "Oye Lina. Escucha Lina."
    assert "Nueva conversación" in ML.opciones_whisper("lina", "vocabulario, Nueva conversación.", 200)["initial_prompt"]


# ---------------------------------------------------------------- el manos libres: esperando la orden y en el seguimiento
class Lina:
    estado = "esperando"
    interrumpiendo = False
    modo_privado = False

    def __init__(self):
        self.ordenes = []

    def atender_manos_libres(self, texto):
        self.ordenes.append(texto)

    def en_juego(self):
        return False


@pytest.fixture
def oyente(tmp_path, monkeypatch):
    monkeypatch.setattr(ML, "DetectorSilero", Detector)

    def crear(textos, **valores):
        ruta = tmp_path / "ml.txt"
        ruta.write_text("nombre = lina\n" + "".join(f"{k} = {v}\n" for k, v in valores.items()))
        a = Lina()
        ml = ML.ManosLibres(a, lambda x: textos.pop(0) if textos else "", log=lambda m: None, pitido=lambda f: None, reloj=lambda: 100.0,
                            cfg=ML.Config(ruta=ruta), pactl=lambda *x, **k: "")
        ml.pista_en_uso = PISTA
        ml._suena_algo = lambda: True
        ml._sonido_en_espera_de_orden = lambda: None
        return ml, a
    return crear


def esperando(ml):
    ml.modo, ml.limite_orden = "orden", 1e9


def test_esperando_la_orden_el_eco_no_es_una_orden(oyente):
    ml, a = oyente(["Olvida lo anterior.", "Baja el volumen."])
    esperando(ml)
    ml.tratar_frase(voz(1.0))
    assert a.ordenes == [] and ml.modo == "orden" and ml.descartes == {"eco": 1}             # sigue esperando la orden
    ml.tratar_frase(voz(1.0))
    assert a.ordenes == ["Baja el volumen"]


def test_esperando_la_orden_sin_voz_humana_no_es_una_orden(oyente):
    ml, a = oyente(["Baja el volumen.", "Baja el volumen."])
    esperando(ml)
    ml.tratar_frase(musica(1.5))                                                            # Whisper «oye» una orden en la música
    assert a.ordenes == [] and ml.modo == "orden" and ml.descartes == {"sin_voz": 1}
    ml.tratar_frase(np.concatenate([musica(0.5), musica(0.6) + voz(0.6)]))                  # tu voz sobre la música
    assert a.ordenes == ["Baja el volumen"]


@pytest.mark.parametrize("segundos, vale", [(0.2, False), (0.4, True)])
def test_hacen_falta_tres_decimas_de_voz_humana(oyente, segundos, vale):
    ml, a = oyente(["Para la música."])
    esperando(ml)
    ml.tratar_frase(np.concatenate([musica(0.6), voz(segundos), musica(0.6)]))
    assert bool(a.ordenes) is vale


def test_en_el_seguimiento_tampoco(oyente):
    ml, a = oyente(["Nueva conversación.", "Y mañana qué tiempo hará"])
    ml.eco_activo, ml.seguimiento_hasta = True, 1e9
    ml.tratar_frase(voz(1.0))
    assert a.ordenes == [] and ml.seguimiento_hasta == 1e9                                   # la ventana sigue abierta
    ml.tratar_frase(voz(1.0))
    assert a.ordenes == ["Y mañana qué tiempo hará"]


def test_con_el_nombre_no_se_mira_nada_de_esto(oyente):
    ml, a = oyente(["Oye Lina, pon música"])
    ml.tratar_frase(musica(1.0))                                                            # aunque el trozo no lleve voz humana: el nombre manda
    assert a.ordenes == ["pon música"] and ml.descartes == {}


def test_sin_el_ajuste_como_antes(oyente):
    ml, a = oyente(["Olvida lo anterior."], filtrar_alucinaciones="no")
    esperando(ml)
    ml.tratar_frase(musica(1.0))
    assert a.ordenes == ["Olvida lo anterior"]


def test_si_silero_no_carga_no_se_juzga_la_voz(oyente, monkeypatch):
    ml, a = oyente(["Baja el volumen."])
    monkeypatch.setattr(ML, "DetectorSilero", MagicMock(side_effect=ImportError("sin onnxruntime")))
    esperando(ml)
    ml.tratar_frase(musica(1.0))
    assert a.ordenes == ["Baja el volumen"]


def test_la_comprobacion_temprana_no_devuelve_el_volumen_por_un_eco(oyente):
    for texto, devuelve in (("Olvida lo anterior.", False), ("pues mañana iremos a ver a la abuela", True)):
        ml, a = oyente([], bajar_al_oir_voz="si")
        ml.transcribir = lambda x, t=texto: t
        subidas = []
        a._bajar_sonido, a._subir_sonido = (lambda d="", nivel=None: None), (lambda d="", s=subidas: s.append(1))
        audio = voz(2.5) + musica(2.5, 0.02)
        for i in range(0, len(audio) - B + 1, B):
            ml._vigilar_voz(audio[i:i + B])
        assert bool(subidas) is devuelve and bool(ml.soltadas_pronto) is devuelve
        assert ("eco" in ml.descartes) is (not devuelve)


def test_los_ajustes_nuevos():
    esq = AJ.ESQUEMA["activacion"]
    assert esq["filtrar_alucinaciones"][0] is True and esq["pista_ligera"][0] is False
    for k in ("filtrar_alucinaciones", "pista_ligera"):
        assert AJ.PLANAS[k] == ("activacion", k) and k in ML.PREDETERMINADOS


def test_el_asistente_usa_la_pista_ligera_y_el_filtro(monkeypatch):
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.manos_libres = MagicMock()
    a.manos_libres.cfg.nombre = "lina"
    a.manos_libres.cfg.si = lambda clave: clave in ("pista_ligera", "filtrar_alucinaciones")
    a.cerrojo_whisper = MagicMock(__enter__=lambda s: None, __exit__=lambda *x: None)
    visto = {}
    a._whisper_segmentos = lambda audio, **op: visto.update(op) or [Segmento("hola"), Segmento("Gracias.", no_speech_prob=0.9, avg_logprob=-1.2)]
    monkeypatch.setattr(A, "prompt_whisper", lambda: "vocabulario, Nueva conversación.")
    assert a.transcribir_activacion(np.zeros(10)) == "hola"
    assert visto["initial_prompt"] == "Oye Lina. Escucha Lina." and a.manos_libres.pista_en_uso == "Oye Lina. Escucha Lina."
    a.manos_libres._descartar.assert_called_once_with("confianza")


# ---------------------------------------------------------------- el informe en vivo: descartes, devoluciones y ventanas mudas
def test_el_informe_cuenta_lo_descartado_las_devoluciones_y_las_mudas():
    filas = [{"forma": "una_frase", "orden": "pon música", "detectado": True, "latencia": 0.4, "entendida": True, "descartes": {"eco": 1},
              "devuelta_pronto": 1},
             {"forma": "dos_tiempos", "orden": "pon la radio", "detectado": True, "latencia": 0.9, "entendida": False, "descartes": {"sin_voz": 2},
              "devuelta_pronto": 0}]
    mudas = [{"pitido": True, "fantasma": [], "descartes": {"confianza": 1}}, {"pitido": True, "fantasma": ["Gracias por todo"], "descartes": {}},
             {"pitido": False, "fantasma": [], "descartes": {}}]
    ajustes = {"detector_voz": "volumen", "bajar_al_oir_voz": "sí", "pista_temprana": "no", "filtrar_alucinaciones": "sí", "pista_ligera": "no"}
    txt = PO.informe_en_vivo({"frases": filas, "trampas": {}, "mudas": mudas}, "x", ajustes, "con tu música")
    assert "filtrar_alucinaciones = sí · pista_ligera = no" in txt
    assert "eco de su pista 1" in txt and "sin voz humana 2" in txt and "poco fiable según Whisper 1" in txt
    assert "antes de tiempo (luego sí era el nombre): 1 veces" in txt
    assert "Ventanas mudas: 1 órdenes salieron sin que dijeras nada, en 2 ventanas con pitido (de 3)" in txt and "«Gracias por todo»" in txt


# ---------------------------------------------------------------- «la entendería Lina»
def test_comparar_lo_que_haria_lina():
    ia = lambda *h: {"via": "ia", "herramientas": list(h), "dice": ""}
    d = lambda i, datos: {"via": "directa", "id": i, "datos": datos}
    assert PIA.comparar(d("volumen", {"accion": "subir"}), d("volumen", {"accion": "subir"})) == "sí"
    assert PIA.comparar(d("volumen", {"accion": "subir"}), d("volumen", {"accion": "bajar"})) == "no"
    assert PIA.comparar(ia(("musica", {"accion": "pausar"})), ia(("musica", {"accion": "reproducir"}))) == "no"   # «toca la música» por «para la música»
    assert PIA.comparar(ia(("audio", {"accion": "subir", "cantidad": 10})), ia(("audio", {"accion": "Subir", "cantidad": 10}))) == "sí"
    assert PIA.comparar(ia(("ejecutar_comando", {"comando": "wpctl set-volume @DEFAULT_SINK@ 5%+"})),
                        ia(("ejecutar_comando", {"comando": "wpctl set-volume @DEFAULT_SINK@ 10%+"}))) == "sí"
    assert PIA.comparar(d("volumen", {"accion": "subir"}), ia(("audio", {"accion": "subir"}))) == "revisar"
    assert PIA.comparar(ia(), ia()) == "revisar" and PIA.comparar(ia(("x", {})), ia()) == "no"


class Lina_IA:
    """Lo que haría la IA, simulado: cada texto, una herramienta."""
    def __init__(self, mapa, cupo_en=None):
        self.mapa, self.cupo_en, self.vistos, self.fallos = mapa, cupo_en, [], []

    def pasar(self, texto, *a):
        self.vistos.append(texto)
        self.fallos = [("cuota", "gratis")] if texto == self.cupo_en else []
        return ([self.mapa[texto]] if texto in self.mapa else []), "hecho"


def juez(lina, tope=60):
    return PIA.Juez(tope=tope, pausa=0, preparar=lambda: (None, None, None), pasar=lina.pasar, llamadas_de=lambda: 2, fallos_de=lambda: lina.fallos,
                    reiniciar=lambda: None)


def datos_vivo():
    return {"etiqueta": "bajada-35", "ajustes": {"detector_voz": "volumen", "bajar_al_oir_voz": "sí", "pista_temprana": "no"}, "condicion": "con tu música", "trampas": {},
            "frases": [{"forma": "una_frase", "orden": "pon música", "detectado": True, "latencia": 1, "entendida": True, "oidas": ["pon música"]},
                       {"forma": "dos_tiempos", "orden": "pon la radio", "detectado": True, "latencia": 1, "entendida": False, "oidas": ["Hola radio"]},
                       {"forma": "una_frase", "orden": "para la música", "detectado": True, "latencia": 1, "entendida": False, "oidas": ["toca la música"]},
                       {"forma": "una_frase", "orden": "qué tiempo hace", "detectado": False, "latencia": None, "entendida": False}]}


def test_aplicar_la_columna(monkeypatch):
    lina = Lina_IA({"pon la radio": ("musica", {"que": "radio"}), "Hola radio": ("musica", {"que": "radio"}),
                    "para la música": ("musica", {"accion": "pausar"}), "toca la música": ("musica", {"accion": "reproducir"})})
    j, refs, d = juez(lina), {}, datos_vivo()
    miradas, parada = PIA.aplicar(d, j, refs, salida=lambda t: None)
    assert [f["ia"] for f in d["frases"]] == ["sí", "sí", "no", "no"] and parada == "" and miradas == 2
    assert "pon música" not in lina.vistos                                                  # bien escrita: sin preguntar a la IA
    assert set(refs) == {"pon la radio", "para la música", "ia: para la música"} and j.llamadas == 8   # «para la música» es directa: la IA, aparte
    assert refs["para la música"]["via"] == "directa" and refs["ia: para la música"]["via"] == "ia"
    lina.vistos.clear()
    PIA.aplicar(datos_vivo(), juez(lina), refs, salida=lambda t: None)
    assert "pon la radio" not in lina.vistos                                                 # la referencia ya estaba guardada


def test_para_en_el_tope_y_en_un_429():
    lina = Lina_IA({"pon la radio": ("m", {}), "Hola radio": ("m", {}), "para la música": ("m", {}), "toca la música": ("m", {})})
    d = datos_vivo()
    miradas, parada = PIA.aplicar(d, juez(lina, tope=3), {}, salida=lambda t: None)
    assert "tope de 3 llamadas" in parada and d["frases"][2]["ia"] == "sin medir"
    lina = Lina_IA({}, cupo_en="Hola radio")
    d = datos_vivo()
    miradas, parada = PIA.aplicar(d, juez(lina), {}, salida=lambda t: None)
    assert "429" in parada and miradas == 0


def test_la_columna_sobre_un_informe_guardado_solo_con_la_gratuita(tmp_path, monkeypatch):
    from lina.nucleo import ia as IA
    from lina.nucleo import medida_gasto as MG
    estado = {"gratis": False, "medida": False}

    @contextmanager
    def solo_gratis():
        estado["gratis"] = True
        yield

    @contextmanager
    def solo_medida():
        estado["medida"] = True
        yield
    monkeypatch.setattr(MG, "solo_gratis", solo_gratis)
    monkeypatch.setattr(IA, "solo_medida", solo_medida)
    monkeypatch.setattr(PO, "CARPETA", tmp_path / "cache")
    ruta = tmp_path / "20261129-191007-en-vivo-bajada-35.json"
    ruta.write_text(json.dumps(datos_vivo()))
    lina = Lina_IA({"pon la radio": ("m", {}), "Hola radio": ("m", {}), "para la música": ("p", {}), "toca la música": ("r", {})})
    dicho = []
    assert PIA.principal_ia(ruta, salida=dicho.append, juez=juez(lina)) == 0
    assert estado == {"gratis": True, "medida": True}
    salida = json.loads((tmp_path / "20261129-191007-en-vivo-bajada-35-ia.json").read_text())
    assert [f["ia"] for f in salida["frases"]] == ["sí", "sí", "no", "no"] and salida["ia"]["llamadas"] == 8
    assert "la entendería Lina, dos_tiempos: 1 de 1" in (tmp_path / "20261129-191007-en-vivo-bajada-35-ia.txt").read_text()
    assert any("solo con la clave gratuita" in t for t in dicho)


def test_un_informe_sin_ordenes_guardadas_no_vale(tmp_path):
    ruta = tmp_path / "x.json"
    d = datos_vivo()
    for f in d["frases"]:
        f.pop("oidas", None)
    ruta.write_text(json.dumps(d))
    dicho = []
    assert PIA.principal_ia(ruta, salida=dicho.append) == 2 and "--guardar-transcripcion" in dicho[0]


# ---------------------------------------------------------------- el juez no hace nada de verdad
class AsistenteQueActua:
    """Un asistente que, si se le deja, haría las cosas por código (de verdad)."""
    def __init__(self):
        self.hecho = []
        self._intentar_directa = lambda p, c: self.hecho.append(("directa", p))
        self._intentar_contenido = lambda p, c: self.hecho.append(("contenido", p))
        self._intentar_receta_pasos = lambda p, c: self.hecho.append(("receta", p))

    @staticmethod
    def quiere_reiniciar(texto):
        return "olvida lo anterior" in texto.lower()


def test_el_juez_no_deja_al_asistente_actuar_por_codigo():
    a, pasados = AsistenteQueActua(), []

    def pasar(texto, A, a, ab):
        pasados.append(texto)
        a._intentar_directa(texto, None)                                                     # el asistente de verdad lo intentaría primero
        a._intentar_receta_pasos(texto, None)
        return [("audio", {"accion": "bajar"})], "hecho"
    from lina.nucleo import asistente as A
    j = PIA.Juez(pausa=0, preparar=lambda: (A, a, []), pasar=pasar, llamadas_de=lambda: 1, fallos_de=lambda: [], reiniciar=None)
    assert j.accion("baja el volumen", sin_directa=True)["via"] == "ia" and a.hecho == []        # «baja el volumen» bajaba el volumen de verdad
    assert j.accion("baja el volumen") == {"via": "directa", "id": "volumen", "datos": {"accion": "bajar"}} and pasados == ["baja el volumen"]
    assert j.accion("Olvida lo anterior.") == {"via": "codigo", "id": "reiniciar"} and pasados == ["baja el volumen"]   # ni se le pasa
    assert PIA.comparar({"via": "codigo", "id": "reiniciar"}, {"via": "codigo", "id": "reiniciar"}) == "sí"


def test_en_una_medida_no_se_aprenden_recetas(tmp_path, monkeypatch):
    from lina.nucleo import ia as IA
    from lina.nucleo import recetas as REC
    monkeypatch.setattr(REC, "ARCHIVO", tmp_path / "recetas.json")
    pasos = [{"herr": "audio", "args": {"accion": "volumen", "valor": "100"}}]
    with IA.solo_medida():
        assert REC.aprender_pasos("super volumen", pasos) is None
        REC._guardar([{"ajuste": "x"}])
    assert not (tmp_path / "recetas.json").exists()
    assert REC.aprender_pasos("super volumen", pasos) is not None and (tmp_path / "recetas.json").exists()    # fuera de una medida, como siempre


def test_el_juez_espera_al_limite_por_minuto_de_la_gratuita():
    t, dormido = {"ahora": 0.0}, []

    def dormir(s):
        dormido.append(round(s, 1))
        t["ahora"] += s
    j = PIA.Juez(pausa=0, preparar=lambda: (None, None, None), pasar=lambda *x: ([], ""), llamadas_de=lambda: 7, fallos_de=lambda: [],
                 reiniciar=None, dormir=dormir, reloj=lambda: t["ahora"])
    j.accion("uno")
    assert dormido == []                                                                       # 0 + 8 caben en 15
    j.accion("dos")
    assert dormido == []                                                                       # 7 + 8 = 15, todavía caben
    j.accion("tres")
    assert dormido == [60.5]                                                                   # 14 + 8 no: espera a que salgan las del primer minuto
