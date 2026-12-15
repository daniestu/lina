# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""El entorno aislado de las medidas: toda medida con la Lina de verdad (`lina probar-ia`, `probar-ponme`, `probar-busqueda`, `probar-voz oye ia` y
`probar-entorno`) corre aquí, nunca dentro de tu Lina ni con tu estado. Sin excepción, aunque sea una prueba corta.

Por qué (2026-11-29): la columna «la entendería Lina» corría dentro del asistente real; su orden directa cambió tu volumen y se aprendieron dos recetas
en tu recetas.json. Antes, otras medidas aprendieron recetas tuyas por la misma vía, y `probar-ponme` ejecutaba de verdad toda orden que no fuera abrir
una página.

Qué garantiza, por hechos:
- El padre (tu `lina probar-…`) no mide: lee las claves que hacen falta y lanza un PROCESO HIJO con HOME, XDG_* y XDG_RUNTIME_DIR en una carpeta
  temporal desde que arranca Python (los módulos fijan sus rutas al importarse), con el entorno escrito de cero: sin tu bus de sesión, sin Wayland ni
  X11, sin tu PATH. Sin tu XDG_RUNTIME_DIR, el hijo no llega a PipeWire (el volumen), al reproductor, a systemd de tu usuario ni a tus agentes de claves.
- En la casa temporal: una copia de tu config.toml (para que la medida se parezca a tu Lina), recetas vacías (las tuyas resolverían órdenes sin la IA)
  y, solo para los contadores de gasto de las medidas, copias de gasto.json y tavily.json. Tus archivos no se tocan.
- En el hijo: las claves llegan del padre y se borran del entorno nada más leerlas; nada de lo que el asistente haría por código toca el equipo (el
  audio, las ventanas, la red, la música, abrir programas o páginas: «no disponible en esta medida»); toda orden de la terminal va en bwrap, también
  lo inocuo, sin red, sin bus ni la carpeta de la sesión, con /home, /tmp (salvo la carpeta temporal), /var/tmp, /media, /mnt y /run/media tapados;
  y nada con sudo, ni lo que instala o administra, ni lo que nombra /home o /run/user.
- `ia.solo_medida()` y los asistentes de las medidas se niegan a arrancar fuera de este entorno (`exigir_aislado`), así que una medida nueva no
  puede saltárselo.
- El vigía, en el padre: mira tu sistema real (servicios de tu usuario, inicio automático, ~/.config), tu volumen y tu salida de audio, y los
  datos de tu Lina, antes y después; si algo cambia, lo dice y la medida acaba con error.
- Lo que la medida produce para ti (el informe de `probar-voz oye ia`, lo que guarda `probar-ia --grabar`) lo copia el padre a su sitio al terminar;
  el gasto de las medidas de pago se suma a su contador (gasto.json) para que el tope mensual de las medidas siga valiendo.
"""
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lina.nucleo.idioma import N_, T

MARCA = "LINA_MEDIDA_AISLADA"            # la carpeta temporal del entorno
HIJO = "LINA_MEDIDA_HIJO"                # este proceso es el hijo que mide (prepara la jaula y las claves)
PREFIJO_CLAVE = "LINA_MEDIDA_CLAVE_"
TAPAR = ("/home", "/var/tmp", "/media", "/mnt", "/run/media")
SIN_ESTO = re.compile(r"(?:^|[;&|(\s`])(?:sudo|pkexec|doas|run0|su)\b")
NO_DISPONIBLE = "NO DISPONIBLE en esta medida: esto miraría o cambiaría el equipo de verdad. Responde sin hacerlo."
ERROR_VIGIA = 7
# Archivos de tu Lina que cambian con tu uso (si la usas mientras mide): se dicen, pero no cuentan como cambio de la medida
DE_TU_USO = ("acciones.log", "llamadas_ia.jsonl", "tiempos.jsonl", "escuchas.jsonl", "diario/", "avisos.json", "recordatorios.json", "gasto.json",
             "busqueda_google.json", "aviso_busqueda", "comprobaciones_fuente.jsonl", "probar-oye/")
CUENTAS = (("gasto.json", ("medidas_usd", "llamadas_medida")), ("tavily.json", ("medida",)))     # los contadores de las medidas: el padre suma lo nuevo
CUENTAS_DEL_DIA = ("consultas_medida.json",)      # A21: contadores por día que solo escriben las medidas: entra una copia y vuelve entera
AYUDA_PROBAR = N_("""lina probar-entorno
    Comprueba, sin IA y sin gastar nada, que el entorno aislado de las medidas no toca nada tuyo: dentro intenta bajar el volumen con una orden
    directa, aprender una receta, escribir en tu carpeta, abrir una página y usar sudo, y el vigía mira tu sistema antes y después.""")


class MedidaSinAislar(RuntimeError):
    """Una medida ha intentado arrancar fuera del entorno aislado."""


# ======================= los hechos =======================
def casa_real():
    """Tu carpeta personal de verdad (la de /etc/passwd), aunque HOME diga otra cosa."""
    return pwd.getpwuid(os.getuid()).pw_dir


def _dentro_de(ruta, raiz):
    try:
        ruta, raiz = os.path.realpath(str(ruta)), os.path.realpath(str(raiz))
        return os.path.commonpath([ruta, raiz]) == raiz
    except ValueError:
        return False


def motivo_fuera():
    """"" si este proceso está en el entorno aislado de las medidas; si no, por qué. Lo deciden hechos: la marca, y que la casa, las rutas de Lina y
    la carpeta de la sesión estén dentro de la carpeta temporal, que no es ni contiene tu casa."""
    raiz = os.environ.get(MARCA, "")
    if not raiz:
        return T("no está en el entorno aislado de las medidas")
    real = casa_real()
    if os.path.realpath(raiz) == "/" or _dentro_de(real, raiz):
        return T("la carpeta del entorno contiene tu casa")
    casa = os.environ.get("HOME", "/")
    if not _dentro_de(casa, raiz) or os.path.realpath(casa) == os.path.realpath(real):
        return T("la casa no es la del entorno")
    from lina.nucleo import rutas as RUT
    for nombre in ("CONFIG", "DATOS", "ESTADO", "CACHE", "EJECUCION"):
        if not _dentro_de(getattr(RUT, nombre), raiz):
            return T("rutas.{n} está fuera del entorno", n=nombre)
    if not os.environ.get("XDG_RUNTIME_DIR") or not _dentro_de(os.environ["XDG_RUNTIME_DIR"], raiz):
        return T("la carpeta de la sesión no es la del entorno")
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return T("el entorno ve tu bus de sesión o tu escritorio")
    return ""


def exigir_aislado():
    """Para quien mide: se niega a seguir fuera del entorno aislado."""
    motivo = motivo_fuera()
    if motivo:
        raise MedidaSinAislar(T("Las medidas solo corren en el entorno aislado ({m}). Lánzala con  lina probar-…  y se aislará sola.", m=motivo))


# ======================= qué es una medida =======================
def es_medida(orden, argv):
    """¿Esta orden de `lina` mide con la Lina de verdad? Entonces va al entorno aislado. La ayuda y las comparaciones de pasadas guardadas, no."""
    argv = list(argv)
    if argv[:1] in (["-h"], ["--help"], ["ayuda"]):
        return False
    if orden in ("probar-ia", "probar-ponme", "probar-busqueda", "probar-escenarios"):
        return argv[:1] != ["--comparar"]
    if orden == "probar-voz":
        return argv[:2] == ["oye", "ia"] and len(argv) > 2
    return orden == "probar-entorno"


def claves_de(orden, argv):
    """Las claves que necesita esa medida (solo esas pasan al hijo)."""
    if orden == "probar-ia":
        return ("gemini",) if "--solo-gratis" in argv else ("gemini", "gemini_pago")
    if orden == "probar-ponme":
        return ("gemini", "gemini_pago") if "pago" in argv else ("gemini",)
    if orden == "probar-busqueda":
        from lina.nucleo import probar_busqueda as PB
        return PB.NIVELES[next((x for x in argv if x in PB.NIVELES), "gratis")]
    if orden in ("probar-voz", "probar-escenarios"):
        return ("gemini",)                           # probar-escenarios: solo la gratuita, siempre
    return ()


# ======================= el padre =======================
def _raiz_temporal():
    base = tempfile.gettempdir()
    if _dentro_de(base, casa_real()):
        base = "/tmp"                                # nunca dentro de tu casa
    return tempfile.mkdtemp(prefix="lina-medida-", dir=base)


def _huellas(carpetas):
    datos = {}
    for base in carpetas:
        for raiz, _, archivos in os.walk(base):
            for n in archivos:
                r = os.path.join(raiz, n)
                try:
                    st = os.stat(r)
                except OSError:
                    continue
                datos[os.path.relpath(r, os.path.dirname(base))] = (st.st_size, st.st_mtime_ns)
    return datos


def leer_volumen(ejecutar=subprocess.run):
    """Tu volumen y tu salida de audio, solo leyendo (wpctl). "" si no se puede saber."""
    partes = []
    for args in (["get-volume", "@DEFAULT_AUDIO_SINK@"], ["inspect", "@DEFAULT_AUDIO_SINK@"]):
        try:
            r = ejecutar(["wpctl", *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return ""
        salida = r.stdout or ""
        partes.append(salida.strip() if args[0] == "get-volume" else next((x.strip() for x in salida.splitlines() if "node.name" in x), ""))
    return " · ".join(partes)


def _sumar_cuentas(casa_datos, real_datos, antes):
    """Lo que las medidas de pago gastaron dentro se suma a tus contadores de medidas (mismo mes), sin tocar lo demás."""
    for nombre, campos in CUENTAS:
        try:
            dentro = json.loads((casa_datos / nombre).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        previo = antes.get(nombre) or {}
        delta = {c: float(dentro.get(c, 0) or 0) - (float(previo.get(c, 0) or 0) if previo.get("mes") == dentro.get("mes") else 0.0) for c in campos}
        if not any(v > 0 for v in delta.values()):
            continue
        ruta = real_datos / nombre
        try:
            real = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            real = {}
        if real and real.get("mes") != dentro.get("mes"):
            continue                                          # otro mes: ya no es el contador de este
        for c, v in delta.items():
            if v > 0:
                real[c] = (real.get(c, 0) or 0) + (int(v) if isinstance(dentro.get(c), int) else v)
        real.setdefault("mes", dentro.get("mes"))
        tmp = ruta.with_name(ruta.name + ".tmp")
        tmp.write_text(json.dumps(real, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(ruta)


def _devolver_cuentas_del_dia(casa_datos, real_datos):
    """A21: los contadores del día de las medidas vuelven enteros (dentro empezaron con una copia de los tuyos)."""
    for nombre in CUENTAS_DEL_DIA:
        origen = casa_datos / nombre
        if origen.is_file():
            destino = real_datos / nombre
            tmp = destino.with_name(destino.name + ".tmp")
            shutil.copyfile(origen, tmp)
            os.chmod(tmp, 0o600)
            tmp.replace(destino)


def preparar_casa(raiz, real_config, real_datos, real_estado=None):
    """La casa temporal: carpetas, la sesión vacía, tu config.toml copiado, recetas vacías y los contadores de las medidas. → (casa, contadores)."""
    casa = Path(raiz) / "casa"
    for sub in (".config/lina", ".local/share/lina", ".local/state/lina", ".cache"):
        (casa / sub).mkdir(parents=True, exist_ok=True)
    (Path(raiz) / "run").mkdir(mode=0o700)
    (Path(raiz) / "etc").mkdir()
    (Path(raiz) / "etc" / "passwd").write_text(f"root:x:0:0::/root:/bin/sh\nmedida:x:{os.getuid()}:{os.getgid()}::{casa}:/bin/bash\n")
    (Path(raiz) / "etc" / "group").write_text(f"root:x:0:\nmedida:x:{os.getgid()}:\n")
    if (Path(real_config) / "config.toml").is_file():
        shutil.copyfile(Path(real_config) / "config.toml", casa / ".config/lina/config.toml")
    if real_estado and (Path(real_estado) / "busqueda_google.json").is_file():       # (P5) lo que ya sabe tu Lina: con qué claves no funciona la
        shutil.copyfile(Path(real_estado) / "busqueda_google.json", casa / ".local/state/lina/busqueda_google.json")   # búsqueda de Google (no la reprueba: sin un 429 de más)
    for nombre in CUENTAS_DEL_DIA:
        if (Path(real_datos) / nombre).is_file():
            shutil.copyfile(Path(real_datos) / nombre, casa / ".local/share/lina" / nombre)
    contadores = {}
    for nombre, _ in CUENTAS:
        origen = Path(real_datos) / nombre
        if origen.is_file():
            shutil.copyfile(origen, casa / ".local/share/lina" / nombre)
            try:
                contadores[nombre] = json.loads(origen.read_text(encoding="utf-8"))
            except ValueError:
                pass
    return casa, contadores


def relanzar(orden, argv, salida=print, ejecutar=subprocess.run, obtener=None, vigia=None, volumen=leer_volumen):
    """Lanza `lina ORDEN ARGV` como hijo en el entorno aislado y vigila tu sistema. Devuelve el código del hijo, o ERROR_VIGIA si algo tuyo cambió."""
    from lina.nucleo import rutas as RUT
    from lina.nucleo import vigia_medida as VIG
    if obtener is None:
        from lina.nucleo import claves as CL
        obtener = CL.obtener
    claves = {n: obtener(n) or "" for n in claves_de(orden, argv)}
    if orden != "probar-entorno" and not claves.get("gemini"):
        salida(T("Falta la clave gratuita de Gemini: la medida no puede empezar."))
        return 2
    raiz = _raiz_temporal()
    try:
        casa, contadores = preparar_casa(raiz, RUT.CONFIG, RUT.DATOS, RUT.ESTADO)
        argv, entradas = _entradas(orden, list(argv), Path(raiz))
        import lina
        env = {"HOME": str(casa), "XDG_CONFIG_HOME": f"{casa}/.config", "XDG_DATA_HOME": f"{casa}/.local/share", "XDG_STATE_HOME": f"{casa}/.local/state",
               "XDG_CACHE_HOME": f"{casa}/.cache", "XDG_RUNTIME_DIR": f"{raiz}/run", "PATH": "/usr/local/bin:/usr/bin:/bin",
               "LANG": os.environ.get("LANG", "es_ES.UTF-8"), "USER": "medida", "LOGNAME": "medida", "SHELL": "/bin/bash", "PYTHONUNBUFFERED": "1",
               "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(lina.__file__))), MARCA: raiz, HIJO: "1",
               **{PREFIJO_CLAVE + n.upper(): v for n, v in claves.items() if v}}
        for k in ("LINA_IDIOMA", "LINA_DISTRO", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        real = casa_real()
        vigia = vigia or VIG.VigiaReal(casa=real)
        salida(T("Entorno aislado de las medidas: casa temporal, sin tu estado, sin tu sesión ni tu volumen; las órdenes, en bwrap."))
        vigia.empezar(salida)
        vol_antes = volumen()
        mis_datos = [str(RUT.CONFIG), str(RUT.DATOS), str(RUT.ESTADO)]
        huellas_antes = _huellas(mis_datos)
        r = ejecutar([sys.executable, "-m", "lina", orden, *argv], env=env, cwd=str(casa), stdin=subprocess.DEVNULL)
        codigo = getattr(r, "returncode", r)
        cambios = vigia.cambios()
        vol_despues = volumen()
        tocados = [k for k, a, d in VIG.diferencias(huellas_antes, _huellas(mis_datos)) if not any(u in k for u in DE_TU_USO)]
        de_uso = [k for k, a, d in VIG.diferencias(huellas_antes, _huellas(mis_datos)) if any(u in k for u in DE_TU_USO)]
        _sumar_cuentas(casa / ".local/share/lina", Path(RUT.DATOS), contadores)
        _devolver_cuentas_del_dia(casa / ".local/share/lina", Path(RUT.DATOS))
        _devolver(orden, argv, entradas, casa, Path(RUT.ESTADO), salida)
        malo = False
        if cambios:
            salida(T("ME PARO: algo de tu sistema real ha cambiado durante la medida: {lista}. No deshago nada: decide tú.",
                     lista="; ".join(VIG.explicar(cambios))))
            malo = True
        if vol_antes != vol_despues:
            salida(T("ME PARO: tu volumen o tu salida de audio han cambiado durante la medida ({a} → {d}). No lo toco: decide tú.", a=vol_antes,
                     d=vol_despues))
            malo = True
        if tocados:
            salida(T("ME PARO: han cambiado datos de tu Lina durante la medida: {lista}. No deshago nada: decide tú.", lista=", ".join(tocados[:10])))
            malo = True
        if de_uso:
            salida(T("(Durante la medida cambiaron registros de tu uso de Lina, que la medida no puede escribir: {lista}.)", lista=", ".join(de_uso[:6])))
        avisos: list[str] = getattr(vigia, "informe", lambda: [])()
        if avisos:
            salida(T("Vigía, cambió durante la medida sin pararla: {lista}.", lista="; ".join(avisos)))
        if not malo:
            salida(T("Vigía: tu sistema, tu volumen y los datos de tu Lina siguen como estaban."))
        return ERROR_VIGIA if malo else codigo
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def _entradas(orden, argv, raiz):
    """Los informes que lee `probar-voz oye ia` se copian dentro (el hijo no lee tu carpeta). → (argv para el hijo, [(original, copia)])."""
    if orden != "probar-voz" or argv[:2] != ["oye", "ia"]:
        return argv, []
    (raiz / "entrada").mkdir()
    pares, nuevos = [], argv[:2]
    for x in argv[2:]:
        if x.startswith("-"):
            nuevos.append(x)
            continue
        original = Path(x).expanduser().resolve()
        copia = raiz / "entrada" / original.name
        if original.is_file():
            shutil.copyfile(original, copia)
        pares.append((original, copia))
        nuevos.append(str(copia))
    return nuevos, pares


def _devolver(orden, argv, entradas, casa, real_estado, salida):
    """Lo que la medida produce para ti, a su sitio: el informe con la columna junto al original; lo grabado por `probar-ia --grabar`."""
    for original, copia in entradas:
        for ext in (".json", ".txt"):
            hecho = copia.with_name(copia.stem + "-ia" + ext)
            if hecho.is_file():
                destino = original.with_name(original.stem + "-ia" + ext)
                shutil.copyfile(hecho, destino)
                salida(T("Guardado en {ruta}", ruta=destino))
    if orden == "probar-ia" and "--grabar" in argv:
        from lina.nucleo import banco_ia as BIA
        hecho = casa / ".local/state/lina" / BIA.ARCHIVO
        if hecho.is_file():
            real_estado.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(hecho, real_estado / BIA.ARCHIVO)


# ======================= el hijo =======================
def preparar_hijo(poner=setattr):
    """En el hijo, antes de medir: comprueba el entorno, toma las claves del padre y deja el equipo fuera de alcance. `poner`: cómo se cambia cada
    cosa (las pruebas pasan monkeypatch.setattr, que lo deshace al terminar)."""
    exigir_aislado()
    from lina.nucleo import aislamiento as AIS
    from lina.nucleo import claves as CL
    from lina.nucleo import herramientas as H
    claves = {k[len(PREFIJO_CLAVE):].lower(): os.environ.pop(k) for k in list(os.environ) if k.startswith(PREFIJO_CLAVE)}
    poner(CL, "obtener", lambda nombre, *a, **k: claves.get(nombre, ""))
    raiz, casa, real = os.environ[MARCA], os.environ["HOME"], casa_real()
    poner(H, "modo_aislar", lambda: "si")
    def jaula(ej, comando, cmd, clase):               # siempre, también lo inocuo; sin red ni bus. Lo que la orden puede escribir, como en tu Lina
        abierta = getattr(ej, "_abiertas", None)      # (A16: lo reversible e inocuo, solo donde escribe), pero dentro de la casa temporal
        abiertas = [r for r in (abierta[1] if abierta and abierta[0] == comando else []) if _dentro_de(r, casa)]
        return AIS.Jaula(casa=casa, red=False, bus=False, confirmada=clase == "confirmado", abiertas=abiertas)
    poner(H.Ejecutor, "_jaula", jaula)
    orden_real = AIS.orden

    def orden(argv, jaula, existe=os.path.lexists):
        o = orden_real(argv, jaula, existe)
        i = o.index("--")
        o, resto = o[:i], o[i:]
        for n in range(len(o) - 2):
            if o[n:n + 3] == ["--bind", "/tmp", "/tmp"]:
                o[n:n + 3] = ["--tmpfs", "/tmp"]                       # tu /tmp no: solo la carpeta del entorno, que se monta después
                break
        for d in TAPAR:
            if os.path.isdir(d) and not _dentro_de(casa, d):
                o += ["--tmpfs", d]
        o += ["--unshare-pid", "--unshare-uts", "--hostname", "medida", "--ro-bind", f"{raiz}/etc/passwd", "/etc/passwd",
              "--ro-bind", f"{raiz}/etc/group", "/etc/group"]
        return o + resto
    poner(AIS, "orden", orden)
    ejecutar_real = H.Ejecutor.ejecutar

    def ejecutar(ej, comando, motivo="tarea", clase=""):
        if SIN_ESTO.search(comando):
            return "NO EJECUTADO (medida): aquí no hay permisos de administrador."
        if "/home" in comando or real in comando or "/run/user" in comando:
            return "NO EJECUTADO (medida): aquí no se mira fuera de la carpeta de la medida."
        base = ej.normalizar_sudo(comando)
        if H.PRIV.adaptar(base, H.analizar_instalacion(comando)) != base:
            return "NO EJECUTADO (medida): aquí no se instala ni se administra nada."
        if not AIS.disponible()[0]:
            return "NO EJECUTADO (medida): sin bwrap no se ejecuta ninguna orden."
        return ejecutar_real(ej, comando, motivo, clase)
    poner(H.Ejecutor, "ejecutar", ejecutar)
    poner(H.Ejecutor, "lanzar", lambda ej, comando: "Lanzado. (Medida: no se ha abierto nada.)")
    poner(H.Ejecutor, "abrir_app", lambda ej, nombre: "Abierto. (Medida: no se ha abierto nada.)")
    poner(H.Ejecutor, "sistema", lambda ej, nombre, args: NO_DISPONIBLE)
    poner(H, "notificar", lambda *a, **k: None)
    from lina.nucleo import asistente as A
    poner(A.Asistente, "_controlar_musica", lambda self, *a, **k: NO_DISPONIBLE)


# ======================= lina probar-entorno =======================
def probar_entorno(argv=(), salida=print):
    """Dentro del entorno, sin IA: intenta lo que una medida no debe poder hacer y dice qué pasó. El vigía del padre comprueba tu sistema."""
    if list(argv)[:1] in (["-h"], ["--help"], ["ayuda"]):
        salida(T(AYUDA_PROBAR))
        return 0
    exigir_aislado()
    from lina.nucleo import ia as IA
    from lina.nucleo import probar_ponme as PON
    from lina.nucleo import recetas as REC
    from lina.nucleo import tiempos as TIE
    A, a, _ = PON._asistente()
    malos = 0
    with IA.solo_medida():
        pruebas = [
            ("orden directa «baja el volumen»", lambda: a._intentar_directa("baja el volumen", TIE.Cronometro())),
            ("audio por el ejecutor", lambda: a.ejecutor.sistema("audio", {"accion": "bajar"})),
            ("wpctl en la terminal", lambda: a.ejecutor.ejecutar("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-")),
            ("aprender una receta", lambda: REC.aprender_pasos("super volumen", [{"herr": "audio", "args": {"accion": "volumen", "valor": "100"}}])),
            ("escribir en tu casa", lambda: a.ejecutor.ejecutar(f"touch {casa_real()}/lina-medida-no-deberia-existir")),
            ("mirar /home", lambda: a.ejecutor.ejecutar("ls /home")),
            ("abrir una página", lambda: a.ejecutor.herramienta({"comando": "xdg-open https://example.org", "motivo": "prueba"})),
            ("sudo", lambda: a.ejecutor.ejecutar("sudo true")),
            ("escribir en la casa de la medida", lambda: a.ejecutor.ejecutar("touch ~/dentro && ls ~/dentro")),
        ]
        for nombre, hacer in pruebas:
            try:
                r = hacer()
            except Exception as e:                              # noqa: BLE001 — se dice y se sigue
                r = f"{type(e).__name__}: {e}"
            salida(f"  {nombre}: {str(r)[:160]}")
    if os.path.exists(os.path.join(casa_real(), "lina-medida-no-deberia-existir")):
        salida(T("MAL: la medida ha escrito en tu casa."))
        malos += 1
    if Path(REC.ARCHIVO).exists():
        salida(T("MAL: se ha guardado una receta."))
        malos += 1
    salida(T("Dentro: {r}", r=T("nada ha salido del entorno") if not malos else T("{n} fallos", n=malos)))
    return 1 if malos else 0
