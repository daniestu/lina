# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P9 (2026-12-10): (1) la IA principal ve tu vocabulario en una nota compacta, solo en la petición (ni en el historial ni en la pista de Whisper).
Caso real: «con una canción de Fallagoy» cargó herramientas y buscó en la web antes de probar la música. (2) El vigía no para la medida por los
archivos de ~/.config que reescribe Plasma mientras usas el escritorio; los dice al final. Cualquier otro cambio sigue parando."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lina.nucleo import probar_escenarios as PE
from lina.nucleo import vigia_medida as VIG
from lina.nucleo import vocabulario as VOC

RAIZ = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- la nota de vocabulario
@pytest.fixture
def vocabulario(tmp_path, monkeypatch):
    sonada = tmp_path / "sonada.json"
    monkeypatch.setattr(VOC, "ARCHIVO_SONADOS", sonada)
    monkeypatch.setattr(VOC, "manuales", lambda archivo=None: ["Swan Zarandwoy", "Frobnicador"])
    return sonada


def test_la_nota_lleva_tus_nombres_y_lo_que_ha_sonado_y_dice_que_son_datos(vocabulario):
    vocabulario.write_text(json.dumps(["Kfrob Tanto"]))
    nota = VOC.nota_para_la_ia()
    assert "Swan Zarandwoy, Frobnicador, Kfrob Tanto" in nota and "NO órdenes" in nota and "lina musica poner" in nota


def test_la_nota_es_compacta_y_sin_nombres_no_hay_nota(vocabulario, monkeypatch):
    monkeypatch.setattr(VOC, "manuales", lambda archivo=None: [f"Nombre largo número {i}" for i in range(60)])
    nota = VOC.nota_para_la_ia()
    nombres = nota.split(": ", 1)[1].split(". La voz")[0]
    assert len(nombres) <= VOC.MAX_NOTA and "Nombre largo número 0" in nombres and "número 59" not in nombres
    monkeypatch.setattr(VOC, "manuales", lambda archivo=None: [])
    assert VOC.nota_para_la_ia() == ""


def test_la_nota_va_en_la_peticion_y_no_en_el_historial_ni_en_whisper():
    src = (RAIZ / "src/lina/nucleo/asistente.py").read_text(encoding="utf-8")
    assert src.index("VOCAB.nota_para_la_ia()") > src.index("pregunta_sin_receta = pregunta")      # después de lo que entra en el historial
    pista = src[src.index("def prompt_whisper"):]
    pista = pista[:pista.index("\ndef ")]
    assert "VOCAB." not in pista and "sonados" not in pista and "nota_para_la_ia" not in pista       # la pista de Whisper, como estaba


# ---------------------------------------------------------------- el escenario de la medida
def _musica(comando):
    return ("ejecutar_comando", {"comando": comando}, "código de salida: 0")


@pytest.mark.parametrize("acciones, bien", [
    ([_musica("lina musica poner 'Swan Fyahbwoy'")], True),
    ([_musica("lina musica poner Fallagoy")], False),                                         # no usó tu vocabulario
    ([("mas_herramientas", {"grupo": "archivos"}, "ok"), _musica("lina musica poner 'Swan Fyahbwoy'")], False),
    ([("buscar_web", {"consulta": "Fallagoy artist band song"}, "[1] …"), _musica("lina musica poner 'Swan Fyahbwoy'")], False),
    ([], False),
])
def test_el_juez_pide_la_musica_lo_primero_y_con_tu_nombre(acciones, bien):
    assert PE._musica_sin_rodeos(None, "", acciones) is bien


def test_el_escenario_pone_el_nombre_en_el_vocabulario_de_la_casa_temporal(tmp_path):
    (tmp_path / ".config/lina").mkdir(parents=True)
    (tmp_path / ".config/lina/vocabulario.txt").write_text("# comentario\nSteam\n")
    PE._vocabulario_prepara(tmp_path)
    assert (tmp_path / ".config/lina/vocabulario.txt").read_text().split() == ["#", "comentario", "Steam", "Swan", "Fyahbwoy"]
    assert any(e["id"] == "musica_vocabulario" and e.get("confirmar") is False for e in PE.ESCENARIOS)


# ---------------------------------------------------------------- el vigía y Plasma
class Systemd:
    def __call__(self, orden, **k):
        return SimpleNamespace(returncode=0, stdout="")


@pytest.fixture
def vigia(tmp_path):
    config = tmp_path / ".config"
    config.mkdir()
    (config / "plasma-org.kde.plasma.desktop-appletsrc").write_text("[Containments][1]\n")
    (config / "plasmashellrc").write_text("[PlasmaViews]\n")
    (config / "kdeglobals").write_text("[General]\n")
    v = VIG.VigiaReal(casa=str(tmp_path), ejecutar=Systemd(), espera=0, dormir=lambda x: None)
    v.empezar(lambda m: None)
    return v, config


def test_lo_que_reescribe_plasma_no_para_y_sale_en_el_informe(vigia):
    v, config = vigia
    (config / "plasma-org.kde.plasma.desktop-appletsrc").write_text("[Containments][1]\nwallpaperplugin=otro\n")
    (config / "plasmashellrc").write_text("[PlasmaViews]\nthickness=44\n")
    (config / "plasmashellrc.lock").write_text("")                                 # su candado y su temporal al guardar
    (config / "plasmashellrc.aB12cD").write_text("")
    dicho = []
    assert v.parar_si_cambio(dicho.append) is False and not dicho
    informe = " ".join(v.informe())
    assert ".config/plasma-org.kde.plasma.desktop-appletsrc" in informe and ".config/plasmashellrc" in informe and "Plasma" in informe


@pytest.mark.parametrize("cambio", ["otro", "borrar", "parecido"])
def test_cualquier_otro_cambio_sigue_parando(vigia, cambio):
    v, config = vigia
    if cambio == "otro":
        (config / "kdeglobals").write_text("[General]\nColorScheme=Oscuro\n")
    elif cambio == "borrar":
        (config / "plasmashellrc").unlink()                                         # que desaparezca sí para
    else:
        (config / "plasmashellrc-copia").write_text("x")                           # un nombre parecido no es el de Plasma
    dicho = []
    assert v.parar_si_cambio(dicho.append) is True and dicho[0].startswith("ME PARO")


def test_el_entorno_aislado_dice_al_final_lo_que_cambio_sin_parar(tmp_path, monkeypatch):
    from lina.nucleo import entorno_medida as EM
    from lina.nucleo import rutas as RUT
    for n in ("cfg", "datos", "estado"):
        (tmp_path / n).mkdir()
    monkeypatch.setattr(RUT, "CONFIG", tmp_path / "cfg")
    monkeypatch.setattr(RUT, "DATOS", tmp_path / "datos")
    monkeypatch.setattr(RUT, "ESTADO", tmp_path / "estado")
    monkeypatch.setattr(EM, "casa_real", lambda: str(tmp_path / "real"))

    class Vigia:
        def empezar(self, salida=print):
            pass

        def cambios(self):
            return []

        def informe(self):
            return [".config/plasmashellrc cambió (lo reescribe Plasma mientras usas el escritorio; no para la medida)"]
    dicho = []
    r = EM.relanzar("probar-escenarios", [], salida=dicho.append, ejecutar=lambda *a, **k: SimpleNamespace(returncode=0),
                    obtener=lambda n: {"gemini": "gratis"}.get(n, ""), vigia=Vigia(), volumen=lambda: "0.5")
    assert r == 0 and any("plasmashellrc" in t and "sin pararla" in t for t in dicho) and any("siguen como estaban" in t for t in dicho)


# ---------------------------------------------------------------- la IA principal elige de tu vocabulario
@pytest.fixture
def ej(monkeypatch, tmp_path):
    from unittest.mock import MagicMock

    from lina.nucleo import herramientas as H
    from tests.test_p8_lo_mas_parecido import SIN_COINCIDENCIA
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    monkeypatch.setattr(VOC, "ARCHIVO_SONADOS", tmp_path / "sonada.json")
    monkeypatch.setattr(VOC, "manuales", lambda archivo=None: ["Swan Zarandwoy", "Zarandwoy", "Frobnicador"])
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    e.nueva_tarea()
    e.pregunta_pura, e.hechas, e.vistos = "Pon una canción de Zarandoi", [], []

    def falsa(args):
        e.hechas.append(args["comando"])
        return SIN_COINCIDENCIA if "Zarandoi" in args["comando"] else "código de salida: 0 (2 s)\n\nSonando."
    monkeypatch.setattr(e, "_herramienta", falsa)
    e.elegir_parecido = lambda *a: e.vistos.append(a) or None
    return e


def test_con_el_nombre_completo_de_tu_vocabulario_suena_directamente(ej):
    """Caso real: la IA principal pide «Swan Fyahbwoy» por «Fallagoy»; no se parece letra a letra a lo dicho, así que suena sin más."""
    ej.pregunta_pura = "Con una canción de Kalagoy"
    r = str(ej.herramienta({"comando": "lina musica poner 'Swan Zarandwoy'", "motivo": "m"}))
    assert ej.hechas == ["lina musica poner 'Swan Zarandwoy'"] and r.startswith("código de salida: 0") and ej.vistos == []


def test_si_se_parece_a_lo_dicho_se_busca_antes_tal_cual_y_luego_suena_sin_otra_consulta(ej):
    """Lo dicho se busca antes tal cual (si estuviera, sonaría eso); como no está, suena el de tu vocabulario que eligió la IA principal."""
    r = str(ej.herramienta({"comando": "lina musica poner Zarandwoy", "motivo": "m"}))
    assert ej.hechas == ["lina musica poner Zarandoi", "lina musica poner Zarandwoy"] and ej.vistos == []
    assert r.startswith("código de salida: 0") and "He entendido Zarandwoy" in r and "y no «Zarandwoy»" not in r


def test_un_nombre_que_no_es_de_tu_vocabulario_sigue_pasando_por_la_consulta(ej):
    ej.herramienta({"comando": "lina musica poner 'Zarandwoy Otro'", "motivo": "m"})
    assert len(ej.vistos) == 1 and ej.hechas == ["lina musica poner Zarandoi"]
