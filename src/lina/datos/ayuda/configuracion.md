# Configuración

Todos los ajustes de Lina están en un único archivo, `~/.config/lina/config.toml`. Se puede editar a mano o con `lina config`. Se relee solo al guardar,
así que casi todo se aplica sin reiniciar (el nombre y la voz piden `systemctl --user restart lina`). Si un valor está mal escrito, Lina usa el de fábrica y lo
dice en el registro (`journalctl --user -u lina`); `lina config comprobar` te lo cuenta también.

```
lina config                              # ver todo
lina config ver voz.velocidad            # un ajuste, con su explicación
lina config poner voz.velocidad 1.2      # cambiarlo
lina config perfil prudente              # cambiar el perfil de autonomía
lina config comprobar                    # revisar el archivo
```

Las listas que se editan a mano siguen aparte: `politica.txt` (reglas de lo crítico), `comandos.txt`, `vocabulario.txt`, `paquetes_confiables.txt` y los precios en `presupuesto.txt`.

## Pedirle a Lina que se configure

Lina conoce su propia documentación, sus comandos y todos sus ajustes con su valor actual (la herramienta `mis_ajustes`), así que no hace falta saber el comando:
se lo pides con tus palabras y ella consulta y lo hace («¿qué voces tienes?», «ponme un ejemplo de cada una», «quédate con la segunda», «habla más rápido»,
«quita el resplandor», «pasa al perfil prudente»). Puede consultar todo, probar voces, elegir voz y cambiar casi cualquier ajuste; se nota al momento.

Las protecciones están en el código, no en lo que ella entienda:

- Lo que da **más permisos** (un perfil más permisivo, categorías en «libre») solo lo cambia si pulsas el atajo y lo pides tú; con «Oye Lina» se niega, por si lo dijera otra voz.
  Tampoco lo hace si en esa petición ha leído algo de internet o de un archivo.
- **Claves y gasto** (el tope, los avisos, el cambio de moneda) no los toca ella: el tope lo subes tú por voz con el atajo («sube el tope de gasto a 20 euros») o en la terminal.
- Lo que aprieta (perfil más prudente) se lo puedes pedir de cualquier forma.

## Perfiles de autonomía

| Perfil | Qué hace |
|---|---|
| `autonomo` (por defecto) | Actúa solo salvo lo crítico, que se confirma con el atajo. |
| `equilibrado` | Igual, pero tras leer contenido de internet frena los cambios libres hasta que confirmes. |
| `prudente` | Pide confirmación para casi todo lo que cambie algo. |

Los interruptores por categoría (`borrado`, `software_de_fuera`, `red_expuesta`, `sesion`, `persistencia`, `archivos_de_paquetes`) valen `perfil` (lo que diga el perfil),
`confirmar` o `libre`. **Tocar discos, el arranque, las cuentas, el dinero y el gasto de Lina se confirma siempre, en todos los perfiles**, y hay bloqueos duros en el código
que no se pueden desactivar. Los perfiles se aplican encima de `politica.txt`: pueden apretar el modo o aflojar categorías, no vaciar lo crítico.

## Todos los ajustes

### [asistente] Identidad

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `nombre` | `"Lina"` | Cómo se llama el asistente. Es también la palabra de activación («Oye Lina»). |
| `idioma` | `"es"` | Idioma de Lina: en el que te habla y te entiende (es = español, en = inglés, experimental). |

### [voz] Voz

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `voz` | `"es_MX-claude-high"` | Voz de Piper. Mira las que hay con:  lina voz |
| `velocidad` | `1.0` | Velocidad al hablar: 1 normal, 1.2 más rápida, 0.8 más lenta. |
| `residente` | `true` | true: la voz de Piper se mantiene cargada en un proceso aparte (se cierra sola tras 10 minutos sin hablar) y las frases salen sin la espera de cargarla cada vez; si falla, se usa el método de siempre. Ocupa algo de memoria mientras está cargada. |
| `reconocimiento_procesador` | `auto` | Dónde se entiende lo que dices: auto (la tarjeta NVIDIA si está lista, con  lina modelos gpu; si no, la CPU), cuda o cpu. En la tarjeta el modelo ocupa alrededor de 1 GB de VRAM mientras Lina está abierta: pon cpu si juegas justo de memoria de vídeo. |
| `reconocimiento_modelo` | `auto` | Modelo de Whisper. auto: «large-v3-turbo» en la tarjeta o «small» en la CPU. Otros: medium, large-v3… (deben estar bajados). |

### [memoria] Memoria de preferencias

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `usar` | `true` | true: Lina tiene en cuenta lo que le pediste recordar («recuerda que mi juego favorito es…») cuando viene al caso. false: sigue guardado pero no lo usa. Se ve y se borra con:  lina memoria |

### [sonido] Sonido mientras te escucha

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `bajar_al_escuchar` | `true` | true: mientras te escucha (atajo u «Oye Lina») baja lo que suena en el ordenador (música, series, juegos) para oírte bien, como el coche, y lo devuelve a como estaba al terminar. No toca el volumen general. |
| `volumen_al_escuchar` | `20` | A qué porcentaje de su volumen baja lo que suena mientras te escucha (20 = a una quinta parte; 0 = lo deja en silencio). |

### [activacion] Manos libres

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `activo` | `true` | false: apaga el manos libres (el atajo sigue funcionando siempre). |

**Pausa del manos libres.** Dile «no me escuches un rato» (como lo digas: lo entiende la IA) o escribe `lina manos-libres pausa [MIN]`: durante 30 minutos, o los que digas, no reacciona a nada: su nombre solo la quita si va con una orden y la IA ve que es para ella (un «Oye Lina» suelto, o una conversación que la nombra, no) (y `lina manos-libres reanudar`). A diferencia de `activo = false`, vuelve sola.

**Sin el nombre** (la ventana de `seguimiento`, o cuando dices el nombre y la orden en la misma frase), antes de hacer nada Lina pregunta a la IA si la frase va para ella o es una conversación entre personas; si no está claro, se calla. Sin el nombre solo contesta, responde a lo que te preguntó o hace lo básico (pausar, el volumen); lo que tiene efecto (poner música, recordatorios, instalar, borrar, abrir…) te pide que lo digas con su nombre.
| `alias` | `""` | Otros nombres que también valen, separados por comas. |
| `prefijos` | `"oye, escucha, hey, ey, eh, hola, oiga, atiende, despierta, ok, vale, oie"` | Palabras que van delante del nombre. |
| `sin_prefijo` | `true` | true: basta con «Lina, …» al principio de la frase. |
| `seguimiento` | `8` | Segundos en los que puedes contestar sin repetir el nombre cuando Lina te ha hecho una pregunta o espera tu «sí»; tras una respuesta normal o un «no te he entendido» no hay ventana (0 = nunca). |
| `espera_orden` | `6` | Segundos que espera tu orden si solo dices «Oye Lina» y callas. |
| `en_juegos` | `false` | true: escucha también con un juego en primer plano. |
| `sensibilidad` | `0.012` | Volumen mínimo para considerar que hablas. Mídelo con:  lina manos-libres nivel |
| `eco` | `"auto"` | auto: cancela el eco si está instalado. no: apagado. |
| `parecido` | `0.78` | Lo parecido que tiene que sonar el nombre (0-1). Más bajo = acepta más variantes (y más falsos avisos). |
| `detector_voz` | `"volumen"` | Cómo corta el manos libres tus frases: `volumen`, el de siempre, o `silero`, un detector de voz humana (Silero VAD, el que trae faster-whisper; en la CPU). Con música o ruido de fondo, con `volumen` un trozo puede durar hasta 15 s antes de que Lina lo mire; con `silero`, lo que dura tu frase. Si Silero no se puede cargar, usa `volumen` y lo dice `lina doctor`. Compáralos con `lina probar-voz oye --detector los-dos`. |
| `bajar_al_oir_voz` | `false` | `true`: si suena algo y el manos libres oye una voz cercana durante un cuarto de segundo, baja el sonido a `bajada_provisional` antes de saber si era para Lina; al oír el nombre lo baja del todo (a `volumen_al_escuchar`). Si al cabo de 1,2 s Whisper ve que esa voz no empezaba con el nombre, o la voz acaba y no hay nombre en 1,5 s, lo devuelve. Usa su propio detector de voz (Silero), así que va con cualquier `detector_voz`. Viene apagado porque en una conversación seguida (dos personas hablando con la tele puesta) bajaba el sonido cada vez que alguien hablaba. Por eso, tras una bajada en falso (la voz no era para Lina) no vuelve a bajar en 10 s; si siguen, esa pausa se dobla hasta 1 minuto, y al llamar a Lina se acaba. Cada bajada en falso queda apuntada (la hora y cuánto duró) y las cuenta `lina tiempos escucha`. |
| `bajada_provisional` | `35` | Con `bajar_al_oir_voz`: a qué porcentaje de su volumen baja lo que suena al oír una voz, hasta saber si era para Lina. `20` es lo mismo que al escuchar; más alto molesta menos cuando no era para ella, pero puede tapar más la orden. Compáralo con `lina probar-voz oye --en-vivo`. |
| `bajada_voz_minima` | `0.0` | Con `bajar_al_oir_voz`: altura mínima de una voz para bajar el sonido (las voces lejanas o de la tele llegan más bajas al micrófono). `0` = automática: el 40 % de la altura de tu voz, medida con `lina manos-libres nivel`; sin esa medida, 3 veces la `sensibilidad`. |
| `filtrar_alucinaciones` | `true` | `true`: el manos libres no toma por orden lo que Whisper se inventa con ruido o música (pasa sobre todo con trozos cortos). Se decide por el sonido y por lo que dice el propio Whisper, nunca por una lista de frases: descarta lo que Whisper da por poco fiable (cree que no hay voz y su texto le sale con poca confianza, o muy repetitivo), lo que solo repite la pista que Lina le da, y, donde no hace falta el nombre (esperando la orden tras el pitido y en el seguimiento), un trozo con menos de 0,3 s de voz humana. |
| `pista_ligera` | `false` | `true`: la pista que el manos libres le da a Whisper lleva solo tu nombre, sin tu vocabulario ni las frases de reinicio (que es lo que Whisper repite cuando se inventa algo). Compáralo con `lina probar-voz oye --en-vivo` antes de dejarlo puesto. |
| `pista_temprana` | `false` | `true`: si una frase dura más de 1,5 s, el manos libres mira su principio en cuanto lo tiene y, si empieza con el nombre, pita (y baja el sonido) sin esperar a que acabes. Cuesta una transcripción más en las frases largas. |
| `fin_por_silencio` | `true` | `true`: con el atajo basta **una** pulsación: deja de escucharte cuando te quedas callado (con el pitido de siempre), y la segunda pulsación sigue terminando antes. `false`: pulsa otra vez para terminar, como siempre. Si no te oye empezar en `espera_atajo` segundos, dice «No te he oído»; si nunca te oye callar (música alta, ruido), deja de escucharte a los 60 s. |
| `silencio_atajo` | `1.0` | Con `fin_por_silencio`: segundos callado que dan la frase por terminada (0,5–3). Con 1 s no se cortó ninguna frase en las pruebas; más bajo responde antes pero puede cortarte en una pausa. Mídelo con tus grabaciones: `lina probar-voz silencio`. |
| `espera_atajo` | `6` | Con `fin_por_silencio`: segundos que espera a que empieces a hablar antes de decir «No te he oído» (2–20). |
| `boton` | `""` | Un botón o una combinación de un dispositivo que **no sea un teclado** (un mando, un pedal, un botón USB) que hace lo mismo que el atajo. Vacío = ninguno, y entonces Lina no abre ningún dispositivo. No se escribe a mano: se elige con `lina boton aprender` (mantienes el botón o la combinación y lo sueltas). Lina lee el dispositivo sin quedárselo: el botón llega también al juego y el mando conserva la vibración. Solo se mira ese botón; en el registro solo consta «botón pulsado». No pide permisos nuevos: si tu usuario no puede leer el dispositivo, `lina boton` y `lina doctor` lo dicen. La IA no puede cambiarlo. |
| `boton_mantener` | `1.0` | Segundos que hay que **mantener** el botón elegido (`boton`) y el botón Home de los mandos para activar a Lina (0–5). Así una pulsación normal en un juego no la activa; el botón llega igual al juego, porque Lina no se queda el dispositivo. `0` = basta pulsar (Home vuelve a ser una pulsación corta). `lina boton aprender` también lo pregunta. La IA no puede cambiarlo. |
| `boton_home` | `false` | `true`: el botón central (Home) de un mando, sin tocar otro botón, hace lo mismo que el atajo: mantenido `boton_mantener` segundos (o una pulsación corta con `0`). Viene apagado porque Steam usa ese botón para abrir su menú: con los dos a la vez, al pulsarlo se abrirían el menú de Steam y Lina. Para un botón propio, `lina boton aprender`. La IA no puede cambiarlo. |

### [autonomia] Autonomía: qué hace solo y qué te pregunta

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `perfil` | `"autonomo"` | autonomo: actúa solo salvo lo crítico · equilibrado: además frena los cambios tras leer contenido de internet · prudente: pide confirmación para casi todo lo que cambie algo. |
| `borrado` | `"perfil"` | Borrar de verdad o muchos archivos de golpe. |
| `software_de_fuera` | `"perfil"` | Instalar o ejecutar software de fuera de las fuentes de confianza (AUR, pip, npm…). |
| `red_expuesta` | `"perfil"` | Cortafuegos, SSH y todo lo que expone tu PC a la red. |
| `sesion` | `"perfil"` | Apagar, reiniciar o cerrar sesión. |
| `persistencia` | `"perfil"` | Crear servicios o tareas automáticas. |
| `archivos_de_paquetes` | `"perfil"` | Modificar archivos de programas instalados (/usr…). |

### [directas] Órdenes directas (sin IA)

Las órdenes claras y de riesgo bajo («abre Firefox», «sube el volumen», «silencia el sonido») se hacen sin llamar a la IA: mucho más rápido y sin gasto. Usan las mismas herramientas y
reglas de seguridad de siempre. Si la frase no está clara (una pregunta, una negación, dos cosas encadenadas) o algo falla, se la dejo a la IA. Mira cuáles hay y pruébalas con `lina directas`.

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `activo` | `true` | true: las órdenes claras y de riesgo bajo («abre Firefox», «sube el volumen») se hacen sin llamar a la IA, mucho más rápido. Mira cuáles y pruébalas con:  lina directas |
| `recetas` | `true` | true: lo que ya me has pedido una vez y salió bien (p. ej. «desactiva la cámara») lo aprendo y, si lo repites con las mismas palabras, lo hago sin llamar a la IA. Mira lo aprendido con:  lina recetas |

### [ia] Inteligencia artificial

Con qué IA habla Lina. Por defecto es Gemini con tu clave gratuita y no hace falta tocar nada. Mira y cambia con `lina ia`. Cambiar de proveedor decide a qué empresa se envía lo que
dices, así que por voz exige el atajo (o se hace en la terminal).

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `proveedor` | `"gemini"` | `gemini`, `anthropic` u `openai` (OpenAI y todo lo compatible: OpenRouter, Groq, Mistral, Ollama, LM Studio, un servidor de tu empresa…). |
| `modelo_rapido` | `""` | Modelo para el día a día. Vacío: el recomendado (con `openai` hay que indicarlo; los ves con `lina ia modelos`). |
| `modelo_profundo` | `""` | Modelo para el modo «a fondo». Vacío: el recomendado, o el rápido si no hay recomendado. Si lo pones, va el primero y, si no responde, siguen los recomendados. |
| `nivel_profundo` | `"auto"` | Cuánto piensa el modelo en el modo «a fondo» (Gemini 3 y 4): auto (high), low, medium, high o xhigh. Lo rápido no cambia. |
| `url_base` | `""` | Solo con `openai`: dirección del servicio si no es OpenAI, p. ej. `http://localhost:11434/v1` (Ollama). En local no hace falta clave. |
| `razonamiento` | `false` | Solo con `openai`: `true` si el modelo es de razonamiento y admite indicar cuánto pensar. |
| `busqueda` | `"auto"` | Búsqueda en internet para lo que cambia (resultados, horarios, noticias, «ponme el partido»). `auto` (de fábrica): la de Google dentro de Gemini si tienes clave de pago con saldo, Tavily si tienes clave (`lina clave tavily`, gratis) y, si no dan nada, Wikipedia y algunas wikis de juegos; sin Tavily ni clave de pago no hay noticias, precios ni horarios. `tavily`: solo Tavily (sin clave, no hay búsqueda). `google`: solo la de Gemini, con clave de pago. `ninguna`: Lina responde con lo que sabe y no avisa de que falta; «búscalo igualmente» busca como `auto` en esa petición. Quien ya tenía `tavily`, `google` o `ninguna` escrito en su `config.toml` lo conserva; `lina doctor` explica qué implica. Lo encontrado se reutiliza 12 minutos. Se aplica en la siguiente petición, sin reiniciar. |
| `aislar` | `"no"` | Aislar las órdenes de la IA con `bwrap` (ver `docs/aislamiento.md`). `no` (de fábrica): como siempre. `auto`: se aíslan si el sistema lo permite (tus claves y los datos de Lina tapados, sin dejar nada que arranque solo y, tras leer contenido de fuera, sin red ni bus); si no, como siempre, y `lina doctor` dice por qué. `si`: sin aislamiento solo se ejecuta lo que solo lee y lo inocuo. `sudo` queda fuera. La IA no puede cambiarlo. |
| `busqueda_reserva` | `false` | `true`: también busca en DuckDuckGo (versión ligera, sin clave) si lo demás no responde, también para «ponme…» y, sin clave de Tavily, dentro de tus fuentes. Apagado de fábrica: en las medidas nos tomó por un robot 59 de 60 veces, desde la primera consulta. Lina no se hace pasar por un navegador para evitarlo. Como mucho le pregunta una vez cada 30 s; si nos bloquea, no le vuelve a preguntar en media hora y `lina doctor` lo cuenta (suele ser por tu dirección IP, y desde Lina no tiene arreglo). DuckDuckGo ve tu consulta y tu dirección IP. Tras un cupo agotado de Tavily no se vuelve a llamar a Tavily hasta el día 1 del mes siguiente (o hasta que guardes otra vez la clave). |
| `tavily_mes` | `1000` | Cuántas búsquedas de Tavily puede hacer Lina al mes, de uso real (las medidas tienen su propio tope de 100 y no cuentan aquí). 1000 es el plan gratuito de Tavily. Al 80 % te llega una notificación; al llegar, Lina deja de llamar a Tavily hasta el día 1 y, con `busqueda = auto`, busca en Wikipedia y en las wikis. `0`: sin tope. Sin clave de pago de Gemini, Tavily es la única vía de datos de hoy (resultados, horarios, precios, noticias): este tope es lo que Lina sabe de hoy. `lina doctor` dice cuántas van. |
| `tope_vram_mb` | `4096` | Lo máximo de memoria de vídeo (MB) que Lina ocupa a la vez, contando Whisper en la tarjeta. El modelo local de reserva (Ollama, cuando Gemini no responde) solo se carga si cabe dentro de este tope y hay esa memoria libre; sin tarjeta gráfica usa la CPU, y con una tarjeta cuya memoria no se puede leer no se carga. |

### [gasto] Gasto con la clave de pago

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `tope_mensual_eur` | `10.0` | Lo máximo que gastas al mes con la clave de pago, en euros. |
| `eur_por_usd` | `0.92` | Cuántos euros vale un dólar (los precios de Google están en dólares). |
| `avisos_porcentaje` | `[50, 80, 100]` | Te aviso al llegar a estos porcentajes del tope. Al 100 % la clave de pago deja de usarse. |

### [privacidad] Privacidad

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `almacen_claves` | `"auto"` | auto: las claves van al llavero del sistema si lo hay (y si no, a un archivo solo tuyo). archivo: siempre archivo. |
| `capturas` | `"preguntar"` | Enviar capturas de tu pantalla a la IA. `preguntar`: aún no has decidido, no se envía ninguna (decídelo con `lina privacidad`) · `si`: cuando hacen falta, nunca en modo privado ni con ventanas sensibles · `no`: nunca. La IA no puede cambiarlo. |
| `registrar_preguntas` | `true` | true: lo que dices y lo que contesto queda en el registro del sistema (journalctl), útil para depurar; nunca en modo privado. false: se omite. |
| `registro_ruido` | `false` | true: se apunta en el registro lo que oye y descarta (solo para depurar). |
| `registrar_tiempos` | `true` | true: se apuntan cuántos segundos tarda cada fase de una petición, cómo termina cada escucha del atajo y los tokens de cada llamada a la IA (solo números, nunca lo que dices). Se ven con:  lina tiempos |

### [avisos] Avisos por iniciativa propia

Apagados de fábrica. Son solo una notificación: Lina no habla ni llama a la IA. `lina avisos` enseña cómo están y qué dirían ahora.

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `disco` | `false` | true: notificación si quedan menos de 5 GB o del 5 % en tu carpeta personal, como mucho una vez al día. |
| `bateria` | `false` | true: notificación si la batería baja del 15 % y se está descargando, una vez por descarga. |
| `actualizaciones` | `false` | true: notificación si hay actualizaciones pendientes, como mucho una vez al día. En Arch necesita `checkupdates` (`pacman-contrib`). |

### [interfaz] Interfaz

| Ajuste | De fábrica | Qué hace |
|---|---|---|
| `indicador` | `true` | Resplandor en los bordes: te escucha (azul), piensa (ámbar), habla (verde). |
| `indicador_color` | `"azul"` | Color al escucharte: azul, rojo, verde, morado, naranja, amarillo, rosa, cian, blanco o #rrggbb. |
| `indicador_grosor` | `40` | Píxeles que entra el resplandor desde el borde. |
| `indicador_intensidad` | `1.0` | Lo fuerte que brilla: 0.1 casi invisible … 1 normal … 2 muy fuerte. |
| `indicador_juegos` | `false` | true: también se dibuja con un juego en primer plano. |
| `indicador_instalar` | `true` | true: si faltan paquetes para dibujarlo, los instala solo (repositorios oficiales). |

## Claves

Las claves (Gemini gratuita, Gemini de pago, Tavily, las de servidores MCP) **no van en `config.toml`**. Se guardan en el llavero del sistema (GNOME Keyring, KWallet…
a través de `secret-tool`, del paquete `libsecret`) y, si no hay llavero, en un archivo con permisos 600 dentro de `~/.config/lina`. Nunca se escriben en pantalla,
no se dictan por voz y Lina las tapa en todo lo que imprime (el registro de `journalctl` no las contiene).

```
lina clave                 # qué claves hay y dónde (sin enseñarlas)
lina clave gemini          # la gratuita
lina clave pago            # la de pago: antes te pide un tope mensual, que es obligatorio
lina clave NOMBRE          # otra, por ejemplo GITHUB_TOKEN para un servidor MCP
lina clave borrar NOMBRE
lina clave migrar          # pasa al llavero las que estén en archivos
```

Para forzar siempre archivo: `lina config poner privacidad.almacen_claves archivo`.

## Venías de una versión anterior

La primera vez que arranca, Lina crea `config.toml` con lo que tenías en `activacion.txt`, `voz.txt`, `presupuesto.txt` (tope, cambio y avisos) y `politica.txt` (perfil).
Los dos primeros se renombran a `.antiguo` para que quede claro qué manda ahora; `presupuesto.txt` y `politica.txt` se quedan donde estaban (precios y reglas).
