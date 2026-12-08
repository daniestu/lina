# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Antes de instalar, ¿ya está? Caso real (2026-12-08): la IA pidió instalar un programa con Flatpak sin mirar que ya estaba instalado con pacman y se
descargó más de 1 GB que no se usaba. Ahora lo mira el código, como un hecho y sin nombres de programas: si lo que pide la orden ya está por cualquier
vía (paquete del sistema, Flatpak, programa en el PATH), no se ejecuta y la IA recibe el hecho como resultado; si repite la misma orden, se ejecuta. Al
usuario no se le pregunta ni se le avisa de nada. Con programas inventados y hechos falsos: no mira el equipo que corre las pruebas."""
from unittest.mock import MagicMock

import pytest

from lina.nucleo import herramientas as H
from lina.nucleo import plataforma as PL
from lina.nucleo import ya_instalado as YI

COMPROBAR_DE_VERDAD = YI.comprobar          # conftest lo apaga en cada prueba; aquí se usa con hechos falsos


@pytest.fixture(autouse=True)
def arch(monkeypatch):
    monkeypatch.setattr(PL, "familia_actual", lambda: "arch")


def equipo(paquetes=(), binarios=(), flatpaks=()):
    """(ejecutar, which, flatpaks) de un equipo inventado: qué paquetes del sistema tiene, qué programas hay en el PATH y qué Flatpak."""
    llamadas = []

    def ejecutar(argv):
        llamadas.append(list(argv))
        if argv[:2] == ["pacman", "-Qq"]:
            return (0, argv[2]) if argv[2] in paquetes else (1, f"error: package '{argv[2]}' was not found")
        if argv[:2] == ["flatpak", "list"]:
            return 0, "\n".join(flatpaks)
        return 1, ""

    def which(nombre):
        return f"/usr/bin/{nombre}" if nombre in binarios else None
    ejecutar.llamadas = llamadas
    return ejecutar, which


def comprobar(comando, **equipo_):
    ejecutar, which = equipo(**equipo_)
    return COMPROBAR_DE_VERDAD(comando, ejecutar=ejecutar, which=which)


# ---------------------------------------------------------------- qué pide instalar cada orden
@pytest.mark.parametrize("comando, esperado", [
    ("sudo pacman -S --noconfirm --needed frobnicador", [("pacman", ["frobnicador"])]),
    ("paru -S --noconfirm frobnicador-git", [("paru", ["frobnicador-git"])]),
    ("yay -S frobnicador zarandaja", [("yay", ["frobnicador", "zarandaja"])]),
    ("flatpak install -y flathub org.ejemplo.Frobnicador", [("flatpak", ["org.ejemplo.Frobnicador"])]),
    ("flatpak install --user org.ejemplo.Frobnicador", [("flatpak", ["org.ejemplo.Frobnicador"])]),
    ("flatpak install -y flathub app/org.ejemplo.Frobnicador/x86_64/stable", [("flatpak", ["org.ejemplo.Frobnicador"])]),
    ("flatpak install flathub frobnicador", [("flatpak", ["frobnicador"])]),
    ("snap install frobnicador --classic", [("snap", ["frobnicador"])]),
    ("sudo apt install -y frobnicador", [("apt", ["frobnicador"])]),
    ("sudo dnf install frobnicador", [("dnf", ["frobnicador"])]),
    ("sudo zypper install frobnicador", [("zypper", ["frobnicador"])]),
    ("timeout 600 sudo pacman -S frobnicador", [("pacman", ["frobnicador"])]),
    ("sudo -n /usr/lib/lina/lina-instalar instalar frobnicador", [("pacman", ["frobnicador"])]),
    ("flatpak install -y flathub org.ejemplo.Frobnicador && flatpak run org.ejemplo.Frobnicador", [("flatpak", ["org.ejemplo.Frobnicador"])]),
    # no instalan nada que se pueda mirar
    ("pacman -Qs frobnicador", []), ("sudo pacman -Syu", []), ("flatpak run org.ejemplo.Frobnicador", []), ("sudo pacman -Rns frobnicador", []),
    ("flatpak install https://ejemplo.org/frobnicador.flatpakref", []), ("sudo apt install --reinstall frobnicador", []),
    ("sudo dnf reinstall frobnicador", []), ("ls /usr/bin", []),
])
def test_lo_que_pide_instalar_cada_orden(comando, esperado):
    assert YI.instalaciones(comando) == esperado


@pytest.mark.parametrize("pedido, corto", [("org.ejemplo.Frobnicador", "frobnicador"), ("frobnicador-git", "frobnicador"), ("frobnicador-bin", "frobnicador"),
                                           ("extra/frobnicador", "frobnicador"), ("frobnicador=1.2-3", "frobnicador"), ("Frobnicador", "frobnicador")])
def test_el_nombre_del_programa(pedido, corto):
    assert YI.nombre_corto(pedido) == corto


# ---------------------------------------------------------------- ¿ya está?, por cualquier vía
def test_el_caso_real_flatpak_de_algo_que_ya_esta_con_el_gestor_del_sistema():
    ya, faltan = comprobar("flatpak install -y flathub org.ejemplo.Frobnicador", paquetes={"frobnicador"}, binarios={"frobnicador"})
    assert ya == [("org.ejemplo.Frobnicador", ["/usr/bin/frobnicador", "paquete frobnicador de pacman"])] and faltan == []
    texto = YI.resultado_para_la_ia(ya, faltan)
    assert texto.startswith("YA INSTALADO: No se ha ejecutado: ya está org.ejemplo.Frobnicador (/usr/bin/frobnicador, paquete frobnicador de pacman).")
    assert "repite exactamente la misma orden y se ejecutará" in texto


def test_al_reves_el_gestor_del_sistema_de_algo_que_ya_esta_en_flatpak():
    ya, _ = comprobar("sudo pacman -S frobnicador", flatpaks=["org.ejemplo.Frobnicador", "org.otro.Zarandaja"])
    assert ya == [("frobnicador", ["Flatpak org.ejemplo.Frobnicador"])]


def test_solo_un_programa_en_el_path_tambien_cuenta():
    ya, _ = comprobar("paru -S frobnicador-git", binarios={"frobnicador"})
    assert ya == [("frobnicador-git", ["/usr/bin/frobnicador"])]


def test_si_no_esta_por_ninguna_via_no_hay_nada_que_decir():
    ya, faltan = comprobar("flatpak install -y flathub org.ejemplo.Frobnicador", paquetes={"zarandaja"}, binarios={"zarandaja"})
    assert ya == [] and faltan == ["org.ejemplo.Frobnicador"]
    assert COMPROBAR_DE_VERDAD("ls /usr/bin", ejecutar=lambda a: (1, ""), which=lambda n: None) is None


def test_varios_paquetes_dice_cuales_estan_y_cuales_no():
    ya, faltan = comprobar("sudo pacman -S --needed frobnicador zarandaja", paquetes={"frobnicador"})
    assert [n for n, _ in ya] == ["frobnicador"] and faltan == ["zarandaja"]
    texto = YI.resultado_para_la_ia(ya, faltan)
    assert "ya está frobnicador (paquete frobnicador de pacman)" in texto and "No está: zarandaja. Si hace falta, instala solo eso." in texto


# ---------------------------------------------------------------- en el Ejecutor: no se ejecuta, la IA lo sabe, y si repite se ejecuta
@pytest.fixture
def ej(monkeypatch):
    monkeypatch.setattr(H, "anotar", MagicMock())
    monkeypatch.setattr(H, "notificar", MagicMock())
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    e.ejecutadas = []
    monkeypatch.setattr(e, "_con_red", lambda comando, motivo, clase: e.ejecutadas.append(comando) or "código de salida: 0 (0 s)\n")
    monkeypatch.setattr(e, "ejecutar", lambda comando, motivo, clase=None: e.ejecutadas.append(comando) or "código de salida: 0 (0 s)\n")
    monkeypatch.setattr(e, "_snapshot_si_hace_falta", lambda motivo: (True, ""))
    return e


def _con_equipo(monkeypatch, **equipo_):
    ejecutar, which = equipo(**equipo_)
    monkeypatch.setattr(YI, "comprobar", lambda comando: COMPROBAR_DE_VERDAD(comando, ejecutar=ejecutar, which=which))


ORDEN = "flatpak install -y flathub org.ejemplo.Frobnicador"


def test_si_ya_esta_no_se_ejecuta_y_la_ia_recibe_el_hecho_sin_avisar_al_usuario(ej, monkeypatch):
    _con_equipo(monkeypatch, paquetes={"frobnicador"}, binarios={"frobnicador"})
    r = ej.herramienta({"comando": ORDEN, "motivo": "instalar frobnicador"})
    assert r.startswith("YA INSTALADO:") and "paquete frobnicador de pacman" in r
    assert ej.ejecutadas == [] and ej.pendientes == []                       # ni se ejecuta ni queda pendiente de un «sí»
    ej.avisar.assert_not_called()
    H.notificar.assert_not_called()                                         # ni una pregunta ni un aviso para el usuario
    assert any("[ya-instalado]" in str(c) for c in H.anotar.call_args_list)  # queda en el registro de acciones


def test_si_la_ia_repite_la_misma_orden_sabiendolo_se_ejecuta(ej, monkeypatch):
    _con_equipo(monkeypatch, paquetes={"frobnicador"})
    assert ej.herramienta({"comando": ORDEN, "motivo": "x"}).startswith("YA INSTALADO:")
    r = ej.herramienta({"comando": "flatpak  install -y flathub   org.ejemplo.Frobnicador", "motivo": "la versión Flatpak, como pidió"})
    assert not str(r).startswith("YA INSTALADO:") and (ej.ejecutadas or ej.pendientes)      # sigue el camino de siempre


def test_otra_orden_distinta_se_vuelve_a_mirar_y_en_otra_peticion_tambien(ej, monkeypatch):
    _con_equipo(monkeypatch, paquetes={"frobnicador"})
    assert ej.herramienta({"comando": ORDEN, "motivo": "x"}).startswith("YA INSTALADO:")
    assert ej.herramienta({"comando": "flatpak install --user flathub org.ejemplo.Frobnicador", "motivo": "x"}).startswith("YA INSTALADO:")
    ej.nueva_tarea()
    assert ej.herramienta({"comando": ORDEN, "motivo": "x"}).startswith("YA INSTALADO:")


def test_si_no_esta_se_instala_como_siempre(ej, monkeypatch):
    _con_equipo(monkeypatch)
    r = ej.herramienta({"comando": ORDEN, "motivo": "instalar frobnicador"})
    assert not str(r).startswith("YA INSTALADO:") and (ej.ejecutadas or ej.pendientes)


def test_si_no_se_puede_mirar_se_instala_como_siempre(ej, monkeypatch):
    def roto(comando):
        raise OSError("sin flatpak")
    monkeypatch.setattr(YI, "comprobar", roto)
    r = ej.herramienta({"comando": ORDEN, "motivo": "x"})
    assert not str(r).startswith("YA INSTALADO:") and (ej.ejecutadas or ej.pendientes)
