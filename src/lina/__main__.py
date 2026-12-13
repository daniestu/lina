# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Punto de entrada:  lina [orden]   (o  python -m lina [orden])"""
import os
import runpy
import signal
import subprocess
import sys

from lina import __version__
from lina.nucleo import rutas as RUT
from lina.nucleo.idioma import N_, T

AYUDA = N_("""Lina {version}: asistente de voz para el escritorio Linux.

  lina                       arranca a Lina (lo normal es que lo haga sola el servicio de usuario)
  lina pulsar                equivale a pulsar el atajo (hablar / terminar de hablar / callarla). Ponlo en el atajo de teclado
  lina di [--voz] "FRASE"    le dices algo por escrito a la Lina en marcha y la respuesta sale aquí (--voz: también en voz alta)
  lina config [ORDEN]        ver y cambiar los ajustes (nombre, voz, perfil de autonomía, gasto…):  lina config ayuda
  lina voz [NOMBRE]          lista las voces o elige una (la descarga si hace falta)
  lina clave [gemini|pago|openai|anthropic|NOMBRE]   guarda una clave (de la IA, de pago, de un servidor MCP…) en el llavero del sistema, sin que se vea ni se dicte
  lina ia [ORDEN]            con qué IA habla Lina (Gemini, Anthropic, OpenAI y compatibles) y cómo cambiarla:  lina ia ayuda
  lina privilegios [instalar|total|quitar]   qué permisos de administrador tiene Lina y cómo dárselos o quitárselos (siempre tras enseñarte lo que se escribe)
  lina privacidad [si|no]    qué se envía a la IA y qué no, y si permites enviar capturas de tu pantalla
  lina olvidar [QUÉ]         borra lo que Lina guarda de ti: diario, registro de acciones, fuentes, recetas, tiempos, registro del sistema (antes enseña qué y cuánto)
  lina directas [probar F]   las órdenes que Lina hace sin llamar a la IA (abrir un programa, volumen…); «probar» dice qué haría con una frase
  lina memoria [borrar ID|todas|medir]   lo que le has pedido recordar («recuerda que…»): verlo y borrarlo; «medir» compara cómo se eligen (--mios: con los tuyos, solo números)
  lina fuentes [añadir "TEMA" WEB|quitar ID|todas]   las webs que eliges para cada tema (de momento solo se guardan)
  lina recetas [probar F|borrar ID]   lo que Lina ha aprendido a hacer y repite sin llamar a la IA; «probar» dice qué haría con una frase
  lina musica ORDEN          controla la música que pone Lina con mpv: poner "Queen" · pausar · reanudar · siguiente · anterior · detener
  lina vocabulario [añadir|quitar NOMBRE]   los nombres que Whisper oye torcidos (los tuyos, y los de lo que ha sonado bien)
  lina probar-voz [--completo|mas|grande|silencio|oye]  graba unas frases tuyas y mide qué Whisper te entiende mejor (motor, modelo, CPU o tarjeta gráfica); «mas» mide ayudas sin VRAM y Ollama, «grande» lo hace con ~95 frases tuyas, «silencio» si el fin de frase por silencio del atajo cortaría alguna, «oye» cuántas veces no se entera de «Oye Lina» con música o ruido (con voces de Piper, nunca la tuya); no cambia nada
  lina probar-escenarios                tareas con el estado preparado (en el entorno aislado, clave gratuita): éxito por el estado final y lo que cuesta
  lina probar-ponme [N]                 pasa una tanda de «ponme el partido / el capítulo…» por tu Lina sin abrir nada y mide si acierta, cuánto tarda y cuántas páginas abre
  lina avisos                qué avisos de disco, batería y actualizaciones tienes encendidos y qué dirían ahora
  lina probar-ia [N] [--grabar]         pasa una tanda de frases por tu Lina sin ejecutar nada y comprueba qué herramientas elige el modelo; --comparar enfrenta pasadas
  lina probar-busqueda [gratis|tavily|pago] [N]   20 preguntas típicas con la Lina de un usuario nuevo: ¿responde con fuente? (con tavily o pago, el 90 % de las válidas)
  lina probar-entorno                  comprueba, sin IA, que el entorno aislado donde corren todas las medidas no toca nada tuyo
  lina tiempos [días|escucha|ia]   en qué fase se va el tiempo de tus peticiones de los últimos días, 14 si no dices (solo números, nada de lo que dices); «escucha»: cómo termina el atajo de escucharte; «ia»: tokens y caché de la IA
  lina manos-libres ORDEN    probar "frase" · eco · nivel · pausa [MIN] · reanudar   (ajustes del manos libres; la pausa son 30 min si no dices, y tu nombre con una orden la quita)
  lina indicador probar      enseña el resplandor de escucha
  lina interfaz ORDEN        diagnostico · preparar · estado   (control de programas con la pantalla)
  lina sistema               qué distribución, gestor de paquetes y escritorio detecta
  lina preparar              (lo hace install.sh) comando, modelos, servicio y atajo; --simular dice lo que haría sin tocar nada
  lina escritorio            qué escritorio detecta y qué puede hacer Lina en él (ventana activa, captura de pantalla, portapapeles)
  lina update [--comprobar]  actualiza Lina (te enseña qué trae y pregunta); --volver deshace la última actualización
  lina doctor [--red]        comprueba la instalación y dice cómo arreglar lo que falle; --informe lo da sin datos personales
  lina bienvenida            te guía para dejar a Lina lista: clave de Gemini, micrófono, nombre, autonomía, privacidad y búsqueda
  lina modelos [estado|gpu]  descarga (o dice si están) el modelo de voz a texto y la voz de Lina; «gpu» deja lista tu tarjeta NVIDIA
  lina atajo [TECLA]         crea el atajo de teclado global para hablar con Lina (KDE y GNOME)
  lina boton [aprender|quitar]   un botón o una combinación de un mando (o de cualquier dispositivo que no sea un teclado) que hace lo mismo que el atajo
  lina uninstall [--todo]    quita lo que instaló Lina; --todo también tus ajustes, claves y datos
  lina mcp [--config]        servidor MCP de Lina para otras IAs
  lina --version
""")


def _pulsar():
    try:
        pid = int(RUT.PID.read_text().strip())
        os.kill(pid, signal.SIGUSR1)
    except (OSError, ValueError):
        print(T("Lina no está arrancada (no encuentro su proceso). Arráncala con:  systemctl --user start lina"), file=sys.stderr)
        return 1
    return 0


def _modulo(nombre, args):
    sys.argv = [nombre] + list(args)
    runpy.run_module(nombre, run_name="__main__")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    orden, resto = (argv[0], argv[1:]) if argv else ("run", [])
    if orden in ("-h", "--help", "ayuda", "help"):
        print(T(AYUDA, version=__version__))
        return 0
    if orden in ("-V", "--version", "version"):
        print(__version__)
        return 0
    from lina.nucleo import entorno_medida as EM
    if EM.es_medida(orden, resto):                      # toda medida con la Lina de verdad, en el entorno aislado (nunca con tu estado)
        if EM.motivo_fuera():
            return EM.relanzar(orden, resto)
        if os.environ.get(EM.HIJO):
            EM.preparar_hijo()
        if orden == "probar-entorno":
            return EM.probar_entorno(resto)
    if orden == "run":
        from lina.nucleo import asistente
        asistente.main()
        return 0
    if orden == "pulsar":
        return _pulsar()
    if orden == "boton":
        from lina.nucleo import boton
        return boton.principal(resto)
    if orden == "di":
        from lina.nucleo import canal
        return canal.principal(resto)
    if orden == "clave":
        from lina.nucleo import claves
        return claves.principal(resto)
    if orden == "config":
        from lina.nucleo import ajustes
        return ajustes.principal(resto)
    if orden == "privilegios":
        from lina.nucleo import privilegios
        return privilegios.principal(resto)
    if orden == "privacidad":
        from lina.nucleo import privacidad
        return privacidad.principal(resto)
    if orden == "olvidar":
        from lina.nucleo import olvidar
        return olvidar.principal(resto)
    if orden == "directas":
        from lina.nucleo import ajustes, directas
        return directas.principal(resto, activo=bool(ajustes.actuales(log=lambda m: None).get("directas", "activo")))
    if orden == "vocabulario":
        from lina.nucleo import vocabulario
        return vocabulario.principal(resto)
    if orden == "musica":
        from lina.nucleo import reproductor
        return reproductor.principal(resto)
    if orden == "probar-voz":
        from lina.nucleo import probar_voz
        return probar_voz.principal(resto)
    if orden == "avisos":
        from lina.nucleo import avisos
        return avisos.principal(resto)
    if orden == "probar-ia":
        from lina.nucleo import banco_ia
        return banco_ia.principal(resto)
    if orden == "probar-ponme":
        from lina.nucleo import probar_ponme
        return probar_ponme.principal(resto)
    if orden == "probar-escenarios":
        from lina.nucleo import probar_escenarios
        return probar_escenarios.principal(resto)
    if orden == "probar-busqueda":
        from lina.nucleo import probar_busqueda
        return probar_busqueda.principal(resto)
    if orden == "memoria":
        from lina.nucleo import memoria
        return memoria.principal(resto)
    if orden == "fuentes":
        from lina.nucleo import fuentes
        return fuentes.principal(resto)
    if orden == "recetas":
        from lina.nucleo import recetas
        return recetas.principal(resto)
    if orden == "tiempos":
        from lina.nucleo import tiempos
        return tiempos.principal(resto)
    if orden == "voz":
        from lina.voz import voces
        return voces.principal(resto)
    if orden == "preparar":
        from lina.nucleo import instalador
        return instalador.preparar(resto)
    if orden in ("uninstall", "desinstalar"):
        from lina.nucleo import instalador
        return instalador.desinstalar(resto)
    if orden == "atajo":
        from lina.nucleo import instalador
        return instalador.atajo_cli(resto)
    if orden == "escritorio":
        from lina.escritorio import sesion
        return sesion.principal(resto)
    if orden in ("update", "actualizar"):
        from lina.nucleo import actualizar
        return actualizar.principal(resto)
    if orden in ("doctor", "diagnostico"):
        from lina.nucleo import doctor
        return doctor.principal(resto)
    if orden in ("bienvenida", "welcome"):
        from lina.nucleo import bienvenida
        return bienvenida.principal(resto)
    if orden == "ia":
        from lina.nucleo import ia_cli
        return ia_cli.principal(resto)
    if orden == "modelos":
        from lina.nucleo import modelos
        return modelos.principal(resto)
    if orden == "manos-libres":
        return _modulo("lina.voz.manos_libres", resto)
    if orden == "indicador":
        return _modulo("lina.voz.indicador", resto)
    if orden == "sistema":
        return _modulo("lina.nucleo.plataforma", resto)
    if orden == "mcp":
        return _modulo("lina.mcp.servidor", resto)
    if orden == "interfaz":
        guion = RUT.PAQUETE / "escritorio" / "interfaz.sh"
        return subprocess.call(["bash", str(guion), *(resto or ["diagnostico"])])
    print(T(AYUDA, version=__version__))
    return 2


if __name__ == "__main__":
    sys.exit(main())
