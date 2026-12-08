# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Antes de instalar, ¿ya está? (diciembre de 2026). La IA pidió «flatpak install … Lutris» sin mirar que Lutris ya estaba instalado con pacman, y se
descargó más de 1 GB que no se usa. Las reglas ya le pedían mirarlo y se lo saltó, así que lo comprueba el código, como un HECHO, sin nombres de
programas: de cada orden que instala (pacman, paru, yay y los demás gestores de las distribuciones, Flatpak y Snap) saca lo que pide, y de cada cosa
mira si ya está por cualquier vía: un paquete del sistema con ese nombre, un Flatpak con ese id (o con esa última parte), o un programa con ese nombre
en el PATH. Si algo ya está, la orden no se ejecuta y la IA recibe el hecho como resultado; decide ella. Si repite la misma orden sabiéndolo, se
ejecuta (eso lo lleva el Ejecutor). Al usuario no se le pregunta ni se le avisa de nada."""
import re
import shlex
import shutil

from lina.nucleo import plataforma as PL

_PREFIJOS = {"sudo", "doas", "pkexec", "env", "nice", "ionice", "timeout", "nohup"}
_ID_FLATPAK = re.compile(r"(?:app/|runtime/)?([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2,})(?:/.*)?")
_SUFIJOS_DE_EMPAQUETADO = ("-git", "-bin", "-appimage")   # lutris-git, x-bin: el mismo programa empaquetado de otra forma (convención del AUR)


def _palabras(trozo):
    try:
        palabras = shlex.split(trozo)
    except ValueError:
        return []
    while palabras and (palabras[0] in _PREFIJOS or palabras[0].startswith("-") or re.match(r"^[A-Za-z_]\w*=", palabras[0])
                        or palabras[0].isdigit()):                     # «timeout 600 pacman …»
        palabras.pop(0)
    return palabras


def instalaciones(comando):
    """[(gestor, [lo que pide instalar])] de cada trozo de la orden que instala. Gestor: el programa («pacman», «paru», «flatpak», «snap»…)."""
    salida = []
    for trozo in re.split(r"&&|\|\||;|\|", str(comando)):
        palabras = _palabras(trozo)
        if not palabras:
            continue
        prog = palabras[0].rsplit("/", 1)[-1]
        args = palabras[1:]
        if prog == "lina-instalar" and args[:1] == ["instalar"]:                  # el ayudante de root de Lina: el gestor del sistema
            nombres = [a for a in args[1:] if not a.startswith("-")]
            if nombres:
                salida.append((PL.FAMILIAS.get(PL.familia_actual(), {}).get("gestor", "sistema"), nombres))
            continue
        if prog in PL.GESTORES_PAQUETES:
            if prog in ("apt", "apt-get", "aptitude", "dnf", "dnf5", "yum") and ("reinstall" in args or "--reinstall" in args):
                continue                                                         # pide reinstalar: ya sabe que está
            operacion, nombres = PL.interpretar(prog, args)
            if operacion == "instalar" and nombres:
                salida.append((prog, nombres))
            continue
        if prog == "flatpak" and "install" in args:
            sueltos = [a for a in args[args.index("install") + 1:] if not a.startswith("-")]
            if any(a.endswith((".flatpakref", ".flatpak")) or "://" in a for a in sueltos):
                continue                                                         # de un archivo o una web: no hay nombre que mirar
            ids = [m.group(1) for a in sueltos if (m := _ID_FLATPAK.fullmatch(a))]
            sin_id = [a for a in sueltos if not _ID_FLATPAK.fullmatch(a)]
            if sin_id and (ids or len(sin_id) > 1):
                sin_id = sin_id[1:]                                              # el primero es el remoto («flathub»)
            if ids or sin_id:
                salida.append(("flatpak", ids + sin_id))
            continue
        if prog == "snap" and args[:1] == ["install"]:
            nombres = [a for a in args[1:] if not a.startswith("-") and "/" not in a and not a.endswith(".snap")]
            if nombres:
                salida.append(("snap", nombres))
    return salida


def nombre_corto(pedido):
    """El nombre del programa de lo que se pide: la última parte de un id de Flatpak (net.ejemplo.Programa → programa), sin versión ni repositorio
    (extra/programa, programa=1.2) y sin el sufijo de empaquetado (-git, -bin)."""
    n = str(pedido)
    m = _ID_FLATPAK.fullmatch(n)
    if m:
        n = m.group(1).rsplit(".", 1)[-1]
    n = re.split(r"[=<>:]", n.rsplit("/", 1)[-1])[0].strip().lower()
    for sufijo in _SUFIJOS_DE_EMPAQUETADO:
        if n.endswith(sufijo) and len(n) > len(sufijo):
            n = n[:-len(sufijo)]
    return n


def _flatpaks_del_equipo(ejecutar):
    codigo, salida = ejecutar(["flatpak", "list", "--app", "--columns=application"])
    return [l.strip() for l in (salida or "").splitlines() if codigo == 0 and _ID_FLATPAK.fullmatch(l.strip())]


def donde_esta(pedido, ejecutar, which=shutil.which, flatpaks=None):
    """Los hechos de que `pedido` ya está («/usr/bin/x», «paquete x de pacman», «Flatpak org.y.X»), o [] si no se encuentra por ninguna vía."""
    corto = nombre_corto(pedido)
    if not corto or not re.fullmatch(r"[a-z0-9][a-z0-9+._-]*", corto):
        return []
    hechos = []
    ruta = which(corto)
    if ruta:
        hechos.append(ruta)
    gestor = PL.FAMILIAS.get(PL.familia_actual(), {}).get("gestor", "")
    for nombre in dict.fromkeys([str(pedido).lower().rsplit("/", 1)[-1].split("=")[0], corto]):
        if _ID_FLATPAK.fullmatch(nombre) or not gestor:
            continue
        if PL.esta_instalado(nombre, ejecutar) is True:
            hechos.append(f"paquete {nombre} de {gestor}")
            break
    for app in (flatpaks if flatpaks is not None else _flatpaks_del_equipo(ejecutar)):
        if app.lower() == str(pedido).lower() or nombre_corto(app) == corto:
            hechos.append(f"Flatpak {app}")
            break
    return hechos


def comprobar(comando, ejecutar=None, which=shutil.which, flatpaks=None):
    """(ya están [(lo pedido, [hechos])], faltan [lo pedido]) de una orden que instala; None si no instala nada que se pueda mirar."""
    pedidas = instalaciones(comando)
    if not pedidas:
        return None
    ejecutar = ejecutar or (lambda argv: PL._correr(argv, 5))
    if flatpaks is None:
        flatpaks = _flatpaks_del_equipo(ejecutar)                         # sin Flatpak en el equipo, la orden falla y queda vacía
    ya, faltan = [], []
    for _, nombres in pedidas:
        for n in nombres:
            hechos = donde_esta(n, ejecutar, which, flatpaks)
            (ya.append((n, hechos)) if hechos else faltan.append(n))
    return ya, faltan


def resultado_para_la_ia(ya, faltan):
    """Lo que recibe la IA como resultado de la orden cuando algo ya estaba: el hecho, y qué hacer si de verdad hace falta."""
    lineas = [f"No se ha ejecutado: ya está {n} ({', '.join(h)})." for n, h in ya]
    if faltan:
        lineas.append(f"No está: {', '.join(faltan)}. Si hace falta, instala solo eso.")
    lineas.append("Usa lo que ya está. Si aun así hay que instalarlo así (por ejemplo, el usuario pidió expresamente esa versión), repite exactamente "
                  "la misma orden y se ejecutará.")
    return "YA INSTALADO: " + " ".join(lineas)
