# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V16 (2026-12-13): el volumen que Lina baja mientras te escucha siempre vuelve. Caso real: «Sonido: bajo lo que suena mientras te escucho (Brave)» a las
19:17:21 y ningún «devuelto»; en el estado de WirePlumber, Brave quedó recordado al 0,008 lineal (el 20 % de pactl), así que sus flujos nuevos nacían al
20 %. Al devolverlo, su flujo ya no sonaba (pausado o sustituido) y se saltaba. Todo simulado: un pactl falso que, como WirePlumber, recuerda el último
volumen de cada programa y se lo pone a sus flujos nuevos. Ninguna prueba toca el volumen de verdad."""
import json

from lina.voz import atenuador as AT


def bloque(ident, pct, app, corked=False):
    return (f'Sink Input #{ident}\n\tDriver: PipeWire\n\tCorked: {"yes" if corked else "no"}\n\tMute: no\n'
            f'\tVolume: front-left: {pct * 655} /  {pct}% / -10.00 dB,   front-right: {pct * 655} /  {pct}% / -10.00 dB\n'
            f'\tProperties:\n\t\tapplication.name = "{app}"\n\t\tapplication.process.id = "999"\n\t\tapplication.process.binary = "{app.lower()}"\n')


class PipeWire:
    """Flujos {id: [volumen, programa, pausado]} y lo que recuerda de cada programa, como WirePlumber."""
    def __init__(self):
        self.flujos, self.recuerda, self.ordenes, self.falla_lista, self.ignora_puestas = {}, {}, [], 0, 0
        self.siguiente = 100

    def nuevo(self, app, pausado=False):
        self.siguiente += 1
        ident = str(self.siguiente)
        self.flujos[ident] = [self.recuerda.get(app, 100), app, pausado]
        return ident

    def __call__(self, *args, tiempo=4):
        if args[0] == "list":
            if self.falla_lista:
                self.falla_lista -= 1
                return None                                   # pactl no responde
            return "\n".join(bloque(i, v, a, c) for i, (v, a, c) in self.flujos.items())
        self.ordenes.append(args)
        if args[0] == "set-sink-input-volume" and args[1] in self.flujos:
            if self.ignora_puestas:
                self.ignora_puestas -= 1
                return ""
            v = int(args[2].rstrip("%"))
            self.flujos[args[1]][0] = v
            self.recuerda[self.flujos[args[1]][1]] = v
        return ""


def hacer(tmp_path, pw=None, **k):
    pw = pw or PipeWire()
    dicho = []
    a = AT.Atenuador(nivel=20, ejecutar=pw, archivo=tmp_path / "sonido_bajado.json", log=dicho.append, dormir=lambda s: None, vigilar=False, **k)
    return pw, a, dicho


def test_caso_real_el_flujo_se_pausa_mientras_escucha_y_aun_asi_vuelve(tmp_path):
    pw, a, dicho = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    assert pw.flujos[brave][0] == 20 and any("bajo Brave 100 % → 20 %" in m for m in dicho)
    pw.flujos[brave][2] = True                                # pausado (Corked: yes) al acabar de escucharte
    assert a.subir() == 1 and pw.flujos[brave][0] == 100 and pw.recuerda["Brave"] == 100
    assert any("devuelvo Brave 20 % → 100 % (comprobado)" in m for m in dicho)


def test_un_flujo_nuevo_del_mismo_programa_nace_bajado_y_tambien_vuelve(tmp_path):
    pw, a, dicho = hacer(tmp_path)
    viejo = pw.nuevo("Brave")
    a.bajar()
    del pw.flujos[viejo]                                       # otro vídeo, un anuncio: Brave cierra el flujo y abre otro
    nuevo = pw.nuevo("Brave")
    assert pw.flujos[nuevo][0] == 20                           # WirePlumber le da el volumen recordado
    assert a.subir() == 1 and pw.flujos[nuevo][0] == 100 and pw.recuerda["Brave"] == 100
    assert any("abrió otro flujo con el volumen bajado" in m for m in dicho)


def test_si_ya_no_suena_queda_pendiente_en_disco_y_vuelve_al_sonar(tmp_path):
    pw, a, dicho = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    del pw.flujos[brave]
    assert a.subir() == 0 and pw.recuerda["Brave"] == 20
    datos = json.loads((tmp_path / "sonido_bajado.json").read_text())
    assert datos["pendientes"]["Brave"]["original"] == 100 and datos["pendientes"]["Brave"]["bajado"] == 20
    assert any("Brave ya no suena; le devolveré 100 %" in m for m in dicho)
    otro = pw.nuevo("Brave")
    assert pw.flujos[otro][0] == 20
    assert a.revisar_pendientes() is False and pw.flujos[otro][0] == 100 and not (tmp_path / "sonido_bajado.json").exists()


def test_tras_un_reinicio_o_una_caida_lo_pendiente_se_recupera(tmp_path):
    pw, a, _ = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()                                                  # y Lina se cae aquí, con Brave al 20 %
    del pw.flujos[brave]
    otro = pw.nuevo("Brave")
    _, b, dicho = hacer(tmp_path, pw)
    assert b.recuperar() == 1 and pw.flujos[otro][0] == 100


def test_lo_que_dejo_bajado_no_se_toma_como_original(tmp_path):
    pw, a, _ = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    del pw.flujos[brave]
    a.subir()                                                  # pendiente: Brave recordado al 20 %
    otro = pw.nuevo("Brave")
    a.bajar()                                                  # vuelve a sonar al 20 % y te pones a hablar antes de que nadie lo arregle
    assert pw.flujos[otro][0] == 20                            # no baja al 4 %
    a.subir()
    assert pw.flujos[otro][0] == 100


def test_si_no_coincide_al_leerlo_se_reintenta(tmp_path):
    pw, a, _ = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    pw.ignora_puestas = 1                                      # la primera orden de devolverlo no se aplica
    assert a.subir() == 1 and pw.flujos[brave][0] == 100
    assert [o for o in pw.ordenes if o[0] == "set-sink-input-volume"][-2:] == [("set-sink-input-volume", brave, "100%")] * 2


def test_si_pactl_no_responde_no_se_pierde(tmp_path):
    pw, a, dicho = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    pw.falla_lista = AT.INTENTOS                               # al subir, pactl no contesta
    assert a.subir() == 0 and "Brave" in a.pendientes
    assert any("pactl no responde" in m for m in dicho)
    assert a.revisar_pendientes() is False and pw.flujos[brave][0] == 100


def test_lo_que_tocas_tu_no_se_toca_ni_queda_pendiente(tmp_path):
    pw, a, dicho = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    pw.flujos[brave][0] = 55
    assert a.subir() == 0 and pw.flujos[brave][0] == 55 and not a.pendientes
    assert any("lo has cambiado tú" in m for m in dicho)


def test_pulsaciones_seguidas_no_bajan_dos_veces_ni_pierden_el_original(tmp_path):
    pw, a, _ = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar(); a.subir(); a.bajar(); a.bajar("manos libres"); a.subir(); a.subir("manos libres")
    assert pw.flujos[brave][0] == 100


def test_el_archivo_de_antes_se_lee_y_se_borra(tmp_path):
    pw = PipeWire()
    brave = pw.nuevo("Brave")
    pw.flujos[brave][0] = 20
    antiguo = tmp_path / "antiguo.json"
    antiguo.write_text(json.dumps({brave: {"original": 100, "bajado": 20, "app": "Brave"}}))
    _, b, _ = hacer(tmp_path, pw, archivo_antiguo=antiguo)
    assert b.recuperar() == 1 and pw.flujos[brave][0] == 100 and not antiguo.exists()


def test_lo_pendiente_se_olvida_si_no_vuelve_a_sonar_en_horas(tmp_path, monkeypatch):
    pw, a, dicho = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    del pw.flujos[brave]
    a.subir()
    a.pendientes["Brave"]["desde"] -= AT.PENDIENTE_HORAS * 3600 + 1
    assert a.revisar_pendientes() is False and not a.pendientes


def test_el_asistente_usa_un_solo_atenuador_para_bajar_subir_y_recuperar():
    from pathlib import Path
    texto = (Path(__file__).resolve().parents[1] / "src/lina/nucleo/asistente.py").read_text(encoding="utf-8")
    assert "ATE.compartido(log).recuperar()" in texto and "self.atenuador = ATE.compartido(log)" in texto and "ATE.Atenuador(" not in texto


def test_vigilar_lo_pendiente_no_reescribe_el_archivo_si_nada_cambia(tmp_path, monkeypatch):
    """V17 (visto en la medida del 2026-12-13): con algo pendiente y sin sonar, el vigilante reescribía sonido_bajado.json cada 1,5 s."""
    pw, a, _ = hacer(tmp_path)
    brave = pw.nuevo("Brave")
    a.bajar()
    del pw.flujos[brave]
    a.subir()
    escrituras = []
    monkeypatch.setattr(a, "_apuntar", lambda: escrituras.append(1))
    for _ in range(5):
        assert a.revisar_pendientes() is True
    assert escrituras == []
    pw.nuevo("Brave")
    assert a.revisar_pendientes() is False and escrituras == [1]
