# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V5a: medir si compensa hablar por frases. Cada petición guarda en tiempos.jsonl los segundos y los tokens de salida de la llamada que escribe la
respuesta (la última con texto y sin herramientas, de las que responden: no el revisor, ni un resumen, ni una mini-consulta), solo números. `lina
tiempos ia` da la puerta escrita antes de medir: en «a fondo», la mediana de lo que se ganaría (esa llamada menos una corta) ≥ 1 s. Proveedor falso,
archivos en tmp_path: sin red ni IA."""
import json

import pytest

from lina.nucleo import ia as IA
from lina.nucleo import proveedores as PROV
from lina.nucleo import tiempos as TIE

AHORA = 1_800_000_000.0
SISTEMA, MENSAJES = "instrucciones", [{"rol": "user", "texto": "una pregunta privada sobre mi banco"}]


class Proveedor:
    nombre = "gemini"

    def __init__(self, respuesta):
        self.respuesta = respuesta

    def turno(self, clave, modelo, sistema, mensajes, **k):
        return self.respuesta


@pytest.fixture(autouse=True)
def sin_registro(monkeypatch):
    monkeypatch.setattr(IA, "_apuntar_llamada", lambda *a, **k: None)     # llamadas_ia.jsonl lo prueban otras pruebas
    IA.recoger_ultima_respuesta()
    yield
    IA.recoger_ultima_respuesta()


def _respuesta(texto="", llamadas=(), sal=120):
    return PROV.Respuesta(texto=texto, llamadas=list(llamadas), uso={"candidatesTokenCount": sal, "promptTokenCount": 5000})


# ---------------------------------------------------------------- qué llamada cuenta como «la que escribe la respuesta»
def test_cuenta_la_ultima_que_trae_texto_sin_herramientas():
    with IA.motivo_llamada("a_fondo"):
        IA._turno_medido(Proveedor(_respuesta(llamadas=[{"nombre": "buscar_web"}], sal=20)), "c", "m", SISTEMA, MENSAJES)
        assert IA.recoger_ultima_respuesta() is None                        # pidió una herramienta: aún no es la respuesta
        IA._turno_medido(Proveedor(_respuesta("Primera versión.", sal=30)), "c", "m", SISTEMA, MENSAJES)
        IA._turno_medido(Proveedor(_respuesta("La respuesta larga de verdad.", sal=150)), "c", "m", SISTEMA, MENSAJES)
    seg, sal = IA.recoger_ultima_respuesta()
    assert sal == 150 and seg >= 0
    assert IA.recoger_ultima_respuesta() is None                            # recogerla la deja a cero


@pytest.mark.parametrize("motivo", ["comprobacion", "resumen", "consulta", "pantalla", "fuente"])
def test_el_revisor_los_resumenes_y_las_consultas_no_cuentan(motivo):
    with IA.motivo_llamada("normal"):
        IA._turno_medido(Proveedor(_respuesta("La respuesta.", sal=90)), "c", "m", SISTEMA, MENSAJES)
    with IA.motivo_llamada(motivo):
        IA._turno_medido(Proveedor(_respuesta("Sí, se cumplió.", sal=3)), "c", "m", SISTEMA, MENSAJES)
    assert IA.recoger_ultima_respuesta()[1] == 90


def test_un_error_o_una_respuesta_vacia_no_cuentan():
    with IA.motivo_llamada("a_fondo"):
        IA._turno_medido(Proveedor(PROV.ErrorIA("servidor", 503, "ocupado")), "c", "m", SISTEMA, MENSAJES)
        IA._turno_medido(Proveedor(_respuesta("   ")), "c", "m", SISTEMA, MENSAJES)
    assert IA.recoger_ultima_respuesta() is None


def test_sin_tokens_de_salida_guarda_solo_los_segundos():
    with IA.motivo_llamada("reintento"):
        IA._turno_medido(Proveedor(PROV.Respuesta(texto="Vale.")), "c", "m", SISTEMA, MENSAJES)
    assert IA.recoger_ultima_respuesta()[1] is None


# ---------------------------------------------------------------- lo que se guarda en tiempos.jsonl: solo dos números
def test_el_registro_lleva_solo_segundos_y_tokens():
    c = TIE.Cronometro(lambda: 0.0)
    c.ultima = (2.34567, 140)
    reg = c.registro("gemini-3.8-flash", "profundo")
    assert reg["ultima"] == [2.346, 140]
    assert "ultima" not in TIE.Cronometro(lambda: 0.0).registro("g", "rapido")    # sin ella, como siempre
    for malo in (("dos", 3), (1.0,), "texto", (-1.0, 3), (True, 3)):
        assert TIE.numeros_de_ultima(malo) is None
    assert TIE.numeros_de_ultima((1.5, "muchos")) == [1.5, None]
    assert all(isinstance(x, (int, float, type(None))) for x in TIE.numeros_de_ultima((1.5, 80)))


def test_el_asistente_la_recoge_con_las_llamadas_de_cada_peticion():
    import inspect
    from lina.nucleo import asistente as A
    fuente = inspect.getsource(A.Asistente._atender)
    assert fuente.count("recoger_ultima_respuesta()") >= 2                  # a cero al empezar, y al cronómetro al acabar
    assert "crono.ultima = recoger_ultima_respuesta()" in fuente


# ---------------------------------------------------------------- la puerta, en  lina tiempos ia
def _reg(dias_atras, seg, sal, modo="profundo"):
    return {"t": int(AHORA - dias_atras * 86400), "ruta": "gemini-3.8-flash", "modo": modo, "herramientas": 0, "fases": {"ia": seg},
            "hasta_oirte": seg, "ultima": [seg, sal]}


def _escribir(tmp_path, regs):
    f = tmp_path / "tiempos.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in regs), encoding="utf-8")
    return f


@pytest.mark.parametrize("largas, decide", [(5.0, "pasa"), (3.4, "no_pasa")])
def test_la_puerta_mira_la_mediana_de_lo_que_se_ganaria(largas, decide):
    regs = [_reg(d, 3.0, 40) for d in range(1, 5)] + [_reg(d, largas, 200) for d in range(1, 8)]
    regs += [_reg(1, 30.0, 900, modo="rapido")]                               # lo rápido no cuenta
    v = TIE.resumir_v5a(regs)
    assert v["n"] == 11 and v["cortas"] == 4 and v["largas"] == 7 and v["referencia"] == 3.0 and v["decide"] == decide
    assert v["ganancia"] == pytest.approx(largas - 3.0)


def test_sin_respuestas_cortas_no_decide():
    v = TIE.resumir_v5a([_reg(1, 6.0, 300), _reg(2, 5.0, 200), {"t": 0, "modo": "profundo", "fases": {}}])
    assert v["n"] == 2 and v["decide"] == "faltan_datos" and v["ganancia"] is None


def test_una_corta_mas_rapida_que_la_referencia_no_resta():
    v = TIE.resumir_v5a([_reg(1, 1.0, 20), _reg(1, 3.0, 20), _reg(1, 9.0, 300)])
    assert v["referencia"] == 2.0 and v["ganancia"] == 1.0                     # 0 (no −1), 1 y 7: mediana 1


def test_lina_tiempos_ia_da_la_puerta(tmp_path):
    regs = [_reg(d, 3.0, 40) for d in range(1, 9)] + [_reg(d, 5.0, 200) for d in range(1, 9)] + [_reg(d, 5.5, 220) for d in range(1, 4)]
    tiempos = _escribir(tmp_path, regs)
    salida = []
    assert TIE.principal_ia([], salida.append, archivo=tmp_path / "llamadas_ia.jsonl", archivo_tiempos=tiempos, ahora=AHORA) == 0
    texto = "\n".join(salida)
    assert "Respuesta por frases (V5a): 19 peticiones a fondo en 7,0 días" in texto
    assert "largas (≥80 tokens) 11, mediana 5,0 s" in texto and "cortas 8, mediana 3,0 s" in texto
    assert "lo que se ganaría hablando por frases: mediana 2,0 s" in texto
    assert "Puerta de V5 (al menos 1 s): pasa" in texto and "provisional" not in texto
    for linea in salida:
        if "V5" in linea or linea.startswith("  "):
            assert len(linea) <= 100, linea


def test_con_menos_de_una_semana_lo_dice_y_sin_datos_tambien(tmp_path):
    salida = []
    TIE.principal_ia([], salida.append, archivo=tmp_path / "llamadas_ia.jsonl", archivo_tiempos=_escribir(tmp_path, [_reg(1, 3.0, 40), _reg(2, 5.0, 200)]),
                     ahora=AHORA)
    assert any("es provisional: la medida es de una semana" in s for s in salida)
    salida = []
    TIE.principal_ia([], salida.append, archivo=tmp_path / "llamadas_ia.jsonl", archivo_tiempos=tmp_path / "no-hay.jsonl", ahora=AHORA)
    assert any("aún no hay peticiones a fondo con su última llamada apuntada" in s for s in salida)
