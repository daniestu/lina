# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6: el modo en vivo de `lina probar-voz oye` (dices tú las frases). La misma lista cada vez, con los ajustes que tengas puestos y diciéndolos; si
te ha oído, cuánto tarda desde que acabas el nombre (o la frase) hasta el pitido y si entiende la orden; las trampas, por frase. Para el servicio y lo
deja como estaba, devuelve siempre el sonido y no guarda nada de lo que oye. Aquí «hablas» por un micrófono simulado: tonos que un «Whisper» simulado
reconoce; sin micrófono, sin Whisper, sin pactl ni systemctl reales."""
import json
import threading
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import probar_oye as PO
from lina.voz import manos_libres as ML

F, B = PO.F, PO.BLOQUE


def tono(hz, seg, nivel=0.3):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def suena(audio, hz):
    e = np.abs(np.fft.rfft(audio))
    f = np.fft.rfftfreq(len(audio), 1 / F)
    banda = e[(f > hz - 8) & (f < hz + 8)]
    return len(banda) and banda.max() > 0.25 * e.max()


def whisper_falso(audio):
    partes = []
    if suena(audio, 440):
        partes.append("Oye Lina,")
    if suena(audio, 550):
        partes.append("pon música")
    if suena(audio, 300):
        partes.append("línea dos, por favor")
    return " ".join(partes)


@pytest.fixture
def cfg(tmp_path):
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\ndetector_voz = volumen\npista_temprana = no\nfiltrar_alucinaciones = no\n")   # tonos, no voz
    c = PO.config_de_medida(ML.Config(ruta=ruta))
    c.guardar = MagicMock(side_effect=AssertionError("el banco nunca escribe tus ajustes"))
    return c


class Persona:
    """Lo que harías tú: cuando el banco dice «Ahora.», dice la frase que toca por el micrófono (en dos tiempos, espera un poco antes de la orden). Las
    frases que le pide el banco las apunta, para saber cuál toca."""

    def __init__(self, sin_oir=()):
        self.meter, self.toca, self.dichas, self.sin_oir = None, None, [], set(sin_oir)

    def abrir_micro(self, meter):
        self.meter = meter
        persona = self

        class Micro:
            def __enter__(self):
                return self

            def __exit__(self, *e):
                persona.meter = None
                return False
        return Micro()

    def decir(self, audio):
        for i in range(0, len(audio) - B + 1, B):                                    # a ritmo de verdad: 30 ms por bloque
            if self.meter:
                self.meter(audio[i:i + B])
            time.sleep(B / F)

    def salida(self, texto):
        self.dichas.append(texto)
        if "Frase " in texto:
            self.toca = "trampa" if "trampa" in texto else ("dos" if "dos tiempos" in texto else "una")
        if texto.strip() == "Ahora." and len(self.dichas) not in self.sin_oir:
            threading.Thread(target=self.hablar, daemon=True).start()

    def hablar(self):
        silencio = np.zeros(int(1.2 * F), dtype=np.float32)
        if self.toca == "una":
            self.decir(np.concatenate([tono(440, 0.6), tono(550, 0.8), silencio]))
        elif self.toca == "dos":
            self.decir(np.concatenate([tono(440, 0.6), silencio]))
            time.sleep(0.6)                                     # espera al pitido, como tú
            self.decir(np.concatenate([tono(550, 0.8), silencio]))
        else:
            self.decir(np.concatenate([tono(300, 0.9), silencio]))


@pytest.fixture
def rapido(monkeypatch):
    monkeypatch.setattr(PO, "EN_VIVO_UNA", ("pon música",))
    monkeypatch.setattr(PO, "EN_VIVO_DOS", ("pon música",))
    monkeypatch.setattr(PO, "ANTES_DE_HABLAR_S", 0.0)
    monkeypatch.setattr(PO, "PAUSA_VIVO_S", 0.5)                                      # más que los 0,35 s que no escucha tras un pitido
    monkeypatch.setattr(PO, "COLA_VIVO_S", 0.1)
    monkeypatch.setattr(PO, "VENTANA_UNA_S", 5.0)
    monkeypatch.setattr(PO, "VENTANA_DOS_S", 7.0)
    monkeypatch.setattr(ML.ManosLibres, "_suena_algo", lambda self: False)
    monkeypatch.setattr(ML, "pc_suena", lambda *a, **k: False)


def es_voz(b):
    return PO.rms(b) > 0.02


# ---------------------------------------------------------------- la lista
def test_la_lista_es_siempre_la_misma_y_usa_tu_nombre():
    uno, dos = PO.frases_en_vivo("lina"), PO.frases_en_vivo("lina")
    assert uno == dos and len(uno) == 20
    assert [f["forma"] for f in uno].count("una_frase") == 10 and len({f["orden"] for f in uno if f["forma"] == "una_frase"}) == 10
    assert uno[0]["dicho"] == "Oye Lina, pon música" and PO.frases_en_vivo("marta")[1]["dicho"].startswith("Oye Marta")


# ---------------------------------------------------------------- cómo se cuenta cada frase
def test_en_dos_tiempos_el_tiempo_va_desde_que_acabas_el_nombre():
    f = {"forma": "dos_tiempos", "orden": "pon música"}
    r = PO.evaluar_en_vivo(f, [(1000, 11.4)], [10.6, 13.0], ["pon música"], 10.0)
    assert r == {"forma": "dos_tiempos", "orden": "pon música", "detectado": True, "latencia": 0.8, "entendida": True}


def test_de_un_tiron_desde_que_acabas_la_frase_y_negativo_si_pita_antes():
    f = {"forma": "una_frase", "orden": "pon música"}
    assert PO.evaluar_en_vivo(f, [(1000, 12.0)], [11.0], ["pon música"], 10.0)["latencia"] == 1.0
    assert PO.evaluar_en_vivo(f, [(1000, 10.8)], [11.5], [], 10.0)["latencia"] == -0.7           # la pista temprana pitó antes de que acabaras


def test_si_no_te_oye():
    r = PO.evaluar_en_vivo({"forma": "una_frase", "orden": "pon música"}, [(400, 12.0)], [11.0], [], 10.0)
    assert not r["detectado"] and r["latencia"] is None and not r["entendida"]


# ---------------------------------------------------------------- de principio a fin, con una persona simulada
def test_medir_en_vivo_de_principio_a_fin(cfg, rapido):
    p = Persona()
    pitidos, bajadas = [], []
    aten = MagicMock()
    datos = PO.medir_en_vivo(whisper_falso, cfg, PO.frases_en_vivo("lina"), ["línea dos, por favor"], salida=p.salida, abrir_micro=p.abrir_micro,
                             pitar=pitidos.append, atenuador=aten, medidor=es_voz)
    assert [f["forma"] for f in datos["frases"]] == ["una_frase", "dos_tiempos"]
    assert all(f["detectado"] and f["entendida"] for f in datos["frases"]), datos
    assert all(f["latencia"] is not None and 0 <= f["latencia"] < 3 for f in datos["frases"])
    assert 1000 in pitidos                                                           # pita de verdad, como Lina
    assert datos["trampas"]["línea dos, por favor"]["activaciones"] == 1             # «línea» se parece a «Lina»: lo cuenta
    assert "transcripcion" not in datos["trampas"]["línea dos, por favor"] and all("transcripcion" not in f for f in datos["frases"])   # sin pedirlo, nada


def test_en_vivo_si_no_dices_nada_no_te_ha_oido(cfg, rapido, monkeypatch):
    monkeypatch.setattr(PO, "VENTANA_UNA_S", 1.0)
    monkeypatch.setattr(PO, "VENTANA_DOS_S", 1.0)
    p = Persona(sin_oir={2, 4, 5, 6, 7, 8, 9, 10})
    datos = PO.medir_en_vivo(whisper_falso, cfg, PO.frases_en_vivo("lina"), [], salida=p.salida, abrir_micro=p.abrir_micro, pitar=lambda f: None,
                             atenuador=MagicMock(), medidor=es_voz)
    assert not any(f["detectado"] for f in datos["frases"])


def test_en_vivo_baja_el_sonido_como_lina_y_con_tus_ajustes(monkeypatch):
    aten = MagicMock()
    a = PO._AsistenteEnVivo(lambda: 0.0, aten)
    a._bajar_sonido("manos libres")
    a._subir_sonido("manos libres")
    aten.bajar.assert_called_once_with("manos libres", None)
    aten.subir.assert_called_once_with("manos libres")
    assert a.bajadas == [0.0] and a.niveles == [20]                                  # sin nivel, el de siempre (volumen_al_escuchar)
    a._bajar_sonido("manos libres", nivel=50)
    assert aten.bajar.call_args[0] == ("manos libres", 50) and a.niveles == [20, 50]


# ---------------------------------------------------------------- la orden: el servicio, el sonido, el informe
class Sistema:
    def __init__(self, activo=True):
        self.activo, self.ordenes = activo, []

    def ejecutar(self, orden, **k):
        self.ordenes.append(orden)
        assert orden[:2] == ["systemctl", "--user"] and orden[2] in ("is-active", "stop", "start"), orden
        r = MagicMock(returncode=0)
        if orden[2] == "is-active":
            r.returncode = 0 if self.activo else 3
        elif orden[2] == "stop":
            self.activo = False
        else:
            self.activo = True
        return r


@pytest.fixture
def entorno(cfg, rapido, tmp_path, monkeypatch):
    monkeypatch.setattr(PO, "RESULTADOS", tmp_path / "estado")
    monkeypatch.setattr(PO, "lina_fuera_del_servicio", lambda activo, pid=None: False)
    monkeypatch.setattr(PO, "_medidor_de_voz", lambda: es_voz)
    monkeypatch.setattr(PO, "TRAMPAS", ("línea dos, por favor",))
    return tmp_path


def _en_vivo(cfg, argv, s, p=None, aten=None, **k):
    p = p or Persona()
    aten = aten or MagicMock()
    r = PO.en_vivo(argv, cfg, "antes", p.salida, lambda t: "", cargar_whisper=lambda d: whisper_falso, ejecutar=s.ejecutar, pactl=lambda *a, **kk: "",
                   abrir_micro=p.abrir_micro, pitar=lambda f: None, atenuador=aten, **k)
    return r, p, aten


def test_en_vivo_para_el_servicio_mide_y_lo_deja_como_estaba(cfg, entorno):
    s = Sistema()
    r, p, aten = _en_vivo(cfg, ["--en-vivo", "--sin-musica", "--trampas"], s)
    assert r == 0 and s.activo and ["systemctl", "--user", "stop", "lina.service"] in s.ordenes
    aten.subir.assert_called_with(todos=True)                                       # el sonido vuelve siempre
    txt = next((entorno / "estado").glob("*en-vivo-antes.txt")).read_text()
    assert "detector_voz = volumen" in txt and "bajar_al_oir_voz = no" in txt and "pista_temprana = no" in txt and "sin música" in txt
    assert "De un tirón" in txt and "En dos tiempos" in txt and "Frases trampa" in txt and "dudosa" in txt
    datos = json.loads(next((entorno / "estado").glob("*en-vivo-antes.json")).read_text())
    assert set(datos) == {"modo", "detector", "etiqueta", "contexto", "frases", "trampas", "mudas", "condicion", "ajustes"}
    assert '"texto"' not in json.dumps(datos) and "trozos" not in json.dumps(datos)    # nada de lo que oyó


def test_en_vivo_interrumpido_vuelve_todo_y_no_guarda(cfg, entorno, monkeypatch):
    monkeypatch.setattr(PO, "medir_en_vivo", MagicMock(side_effect=KeyboardInterrupt))
    s = Sistema()
    r, p, aten = _en_vivo(cfg, ["--en-vivo", "--con-musica"], s)
    assert r == 130 and s.activo and not (entorno / "estado").exists()
    aten.subir.assert_called_with(todos=True)


def test_en_vivo_si_falla_vuelve_todo_y_lo_dice(cfg, entorno, monkeypatch):
    monkeypatch.setattr(PO, "medir_en_vivo", MagicMock(side_effect=OSError("el micrófono ha desaparecido")))
    s = Sistema()
    r, p, aten = _en_vivo(cfg, ["--en-vivo", "--con-musica"], s)
    assert r == 1 and s.activo and any("ha fallado" in d for d in p.dichas)


def test_en_vivo_pide_con_o_sin_musica_y_no_toca_una_lina_de_fuera(cfg, entorno, monkeypatch):
    s = Sistema()
    assert _en_vivo(cfg, ["--en-vivo"], s)[0] == 2 and not s.ordenes[1:]
    monkeypatch.setattr(PO, "lina_fuera_del_servicio", lambda activo, pid=None: True)
    s = Sistema(activo=False)
    assert _en_vivo(cfg, ["--en-vivo", "--sin-musica"], s)[0] == 2
    assert not [o for o in s.ordenes if o[2] in ("stop", "start")]


def test_en_vivo_usa_tus_ajustes_de_ahora(tmp_path, monkeypatch):
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\ndetector_voz = silero\nbajar_al_oir_voz = si\npista_temprana = si\n")
    monkeypatch.setattr(ML, "silero_disponible", lambda: (True, ""))
    monkeypatch.setattr(ML, "leer_nivel", lambda archivo=None: {"voz": 0.21, "ruido": 0.0076})
    a = PO.ajustes_en_uso(PO.config_de_medida(ML.Config(ruta=ruta)))
    assert {k: a[k] for k in ("detector_voz", "bajar_al_oir_voz", "pista_temprana", "bajada_provisional")} == {
        "detector_voz": "silero", "bajar_al_oir_voz": "sí", "pista_temprana": "sí", "bajada_provisional": 35}
    assert "0.084" in a["bajada_voz_minima"] and a["volumen_al_escuchar"] == 20
    monkeypatch.setattr(ML, "silero_disponible", lambda: (False, "x"))
    assert "no carga" in PO.ajustes_en_uso(PO.config_de_medida(ML.Config(ruta=ruta)))["detector_voz"]
