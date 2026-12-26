"""Qué contar cuando el online de 3DS no conecta: la causa y las soluciones, de más a menos fácil.

Aquí solo hay datos y texto; la ventana está en ui/online_guide.py. Radmin VPN va siempre la última.
Lo del router solo sale si se ha elegido abrir el puerto ahí: la conexión automática no lo necesita.
"""
from __future__ import annotations

from dataclasses import dataclass, field

UDP_NOTE = ("La regla se queda en tu router hasta que la borres. Mientras no tengas una sala abierta, "
            "detrás no contesta nadie.")


@dataclass
class Context:
    """Lo que se sabe de este PC para dar los datos exactos y no un texto genérico."""
    port: int
    local_ip: str = ""
    router: str = ""            # dirección del router en casa
    rule: dict = field(default_factory=dict)     # regla abierta a mano: {"ip", "port"}
    public_hint: str = ""       # principio de la IP pública («85.10.»)
    radmin: str = "missing"     # "missing", "off" u "on"
    friend_failed: bool = False  # al amigo ya no le funciona: no se le manda crear la sala
    firewall: bool = True


@dataclass
class Step:
    id: str
    title: str
    lines: list[str]
    action: str = ""            # lo que hace el botón principal
    button: str = ""
    values: list[tuple[str, str]] = field(default_factory=list)      # datos para copiar
    router: bool = False        # enseña «Abrir mi router»
    note: str = ""
    extra: tuple[str, str] | None = None         # (acción, texto) de un botón secundario


@dataclass
class Guide:
    title: str
    text: str
    steps: list[Step]
    short: str = ""             # una línea para el aviso que queda en la pestaña


def _friend(c: Context) -> Step:
    return Step("friend", "Que la sala la cree tu amigo",
                ["Dile a tu amigo que pulse «Crear sala y jugar» en su PokeLauncher.",
                 "Cuando te pase la invitación, pégala en «Unirse a una sala».",
                 "Basta con que funcione en uno de los dos. Para combatir da igual quién la cree."],
                "close", "Vale, se lo digo")


def _enter_router(c: Context) -> str:
    at = f" ({c.router})" if c.router else ""
    return (f"Entra en la página de tu router{at}. El usuario y la contraseña suelen venir en su "
            "pegatina.")


def _upnp(c: Context) -> Step:
    return Step("upnp", "Enciende UPnP en tu router",
                [_enter_router(c),
                 "Busca <b>UPnP</b>. Suele estar en «Avanzado», «NAT», «Puertos» o «Red local».",
                 "Enciéndelo, guarda los cambios y vuelve aquí."],
                "retry", "Comprobar otra vez", router=True,
                note="UPnP deja que los programas de tu casa abran puertos. Si prefieres no encenderlo, "
                     "en la siguiente solución abres solo uno. Si tu compañía tiene app para el "
                     "router, puede que la opción esté ahí.")


def _restart(c: Context) -> Step:
    return Step("upnp", "Reinicia el router y revisa UPnP",
                ["Apaga el router, espera diez segundos y enciéndelo.",
                 _enter_router(c),
                 "Comprueba que <b>UPnP</b> está encendido y vuelve aquí."],
                "retry", "Comprobar otra vez", router=True)


def _port(c: Context, moved: bool = False) -> Step:
    first = _enter_router(c)
    second = ("Busca la regla de PokeLauncher y cámbiala para que tenga estos datos:" if moved else
              "Busca «Abrir puertos», «Reenvío de puertos» o «NAT» y crea una regla con estos datos:")
    return Step("port", "Corrige la regla del router" if moved else "Abre el puerto a mano",
                [first, second,
                 "Guarda. Si el router te deja, reserva siempre esa IP para tu PC: así no habrá que "
                 "cambiar la regla."],
                "manual_done", "Ya está, crear sala",
                values=[("Protocolo", "UDP"), ("Puerto (externo e interno)", str(c.port)),
                        ("IP de tu PC", c.local_ip or "no detectada")],
                router=True,
                note=UDP_NOTE + " Al crear la sala, el launcher pregunta tu IP pública a "
                "checkip.amazonaws.com (un servicio de Amazon) para ponerla en la invitación.")


def _auto() -> Step:
    return Step("auto", "Usa la conexión automática",
                ["Pulsa el botón: no hace falta tocar el router ni instalar nada.",
                 "Copia la invitación y pásasela a tu amigo."],
                "auto", "Crear sala automática",
                note="Usa los servidores gratuitos de iroh: ven vuestras IPs, pero no lo que jugáis.")


def _double(c: Context) -> Step:
    return Step("double", "Conecta el PC al router principal",
                ["Mira si en casa tienes dos aparatos: el router de tu compañía y otro tuyo (un "
                 "router o un sistema Wi-Fi).",
                 "Conecta el PC al de la compañía, por cable o por su Wi-Fi. También vale poner el tuyo "
                 "en «modo punto de acceso».",
                 "Vuelve aquí. Si solo tienes un aparato, pasa a la siguiente solución."],
                "retry", "Comprobar otra vez")


def _radmin(c: Context, action: str = "radmin") -> Step:
    first = {"missing": "Pulsa el botón: el launcher descarga el instalador oficial y lo instala.",
             "off": "Pulsa el botón y enciende Radmin VPN (ON).",
             "on": "Tu Radmin VPN ya está conectado."}[c.radmin]
    text = {"missing": "Instalar Radmin VPN", "off": "Usar Radmin VPN", "on": "Usar Radmin VPN"}
    return Step("radmin", "Último recurso: Radmin VPN",
                [first, "Tu amigo también lo necesita, y tenéis que estar en la misma red de Radmin.",
                 "Con los dos conectados, crea la sala y pásale la invitación."],
                action, text[c.radmin],
                note="Si vas a usarlo siempre, elige «Radmin VPN» en «Opciones de la sala».")


def _retry(lines: list[str], title: str) -> Step:
    return Step("net", title, lines, "retry", "Comprobar otra vez")


def _host_yourself() -> Step:
    return Step("host", "Crea tú la sala",
                ["Pulsa el botón: el launcher abre la sala con la conexión automática.",
                 "Copia la invitación y pásasela a tu amigo para que entre él."],
                "host", "Crear yo la sala")


def build(why: str, c: Context) -> Guide:
    """La guía para esa causa. `why`: las de UpnpError más las propias del recorrido."""
    friend = [] if c.friend_failed else [_friend(c)]
    if why == "offline":
        return Guide("No tienes conexión a Internet",
                     "El launcher no encuentra ninguna red en este PC.",
                     [_retry(["Mira que el cable o el Wi-Fi estén conectados.",
                              "Abre cualquier web para comprobar que carga.",
                              "Vuelve aquí."], "Recupera la conexión")],
                     "Este PC no tiene conexión.")
    if why in ("no_auto", "no_auto_guest"):
        again = _retry(["Abre cualquier web para comprobar que tienes Internet.",
                        "Si usas una VPN de navegar o la red de un instituto o trabajo, prueba sin ella.",
                        "Espera un minuto y prueba otra vez."], "Prueba de nuevo")
        steps = [again, Step("router", "Abre la sala con tu router",
                             ["Pulsa el botón: el launcher le pide a tu router que deje pasar la sala.",
                              "Windows te pedirá permiso: pulsa «Sí».",
                              "Se cierra solo al terminar. No todos los routers lo admiten."],
                             "router", "Probar con mi router"), _radmin(c)]
        if why == "no_auto_guest":
            steps = [again, Step("radmin", "Último recurso: Radmin VPN",
                                 ["Instaladlo los dos y entrad en la misma red de Radmin.",
                                  "Que tu amigo cree la sala otra vez y elija «Radmin VPN».",
                                  "Pega la invitación nueva."], "open_radmin",
                                 "Instalar Radmin VPN" if c.radmin == "missing" else "Abrir Radmin VPN")]
        return Guide("La conexión automática no responde ahora",
                     "No llego a los servidores gratuitos de iroh, que son los que ponen en contacto los "
                     "dos PCs. Puede ser algo suyo o de tu conexión.",
                     steps, "Los servidores de la conexión automática no responden.")
    if why == "no_bridge":
        return Guide("Falta una pieza del launcher",
                     "No he podido abrir pokepuente.exe, el programa de la conexión automática. Lo más "
                     "normal es que el antivirus lo haya apartado.",
                     [_retry(["Abre tu antivirus y mira si ha puesto en cuarentena <b>pokepuente.exe</b>.",
                              "Si está ahí, restáuralo. Si no, descarga PokeLauncher otra vez de su página "
                              "oficial.", "Vuelve aquí."], "Recupera el archivo"), _radmin(c)],
                     "No se ha podido abrir la conexión automática.")
    if why == "no_ip":
        return Guide("No he podido saber tu IP pública",
                     "Hace falta para la invitación: es la dirección a la que se conecta tu amigo.",
                     [_retry(["Comprueba que te cargan las webs.",
                              "Si usas una VPN (de las de navegar), apágala.",
                              "Espera un minuto y prueba otra vez."], "Prueba de nuevo"), *friend,
                      _radmin(c)],
                     "No se ha podido saber tu IP pública.")
    if why == "moved":
        return Guide("La regla de tu router ya no vale",
                     f"La abriste para {c.rule.get('ip', '?')}, puerto {c.rule.get('port', '?')}. Ahora "
                     f"tu PC es {c.local_ip or 'otro'} y la sala usa el puerto {c.port}.",
                     [_port(c, True), _auto(), *friend, _upnp(c), _radmin(c)],
                     "Los datos de tu PC han cambiado y la regla del router no coincide.")
    if why == "cgnat":
        return Guide("Tu compañía no te da una IP propia",
                     "Compartes la IP con otros clientes (se llama CG-NAT), así que nadie puede entrar "
                     "directamente a tu PC. No es un fallo tuyo ni del router.",
                     [_auto(), *friend, _radmin(c)],
                     "Tu compañía comparte tu IP con otros clientes.")
    if why == "double":
        return Guide("Hay otro router por delante del tuyo",
                     "Tu router no está conectado directamente a Internet. Puede que tengas dos routers "
                     "en casa o que tu compañía te dé una IP interna.",
                     [_auto(), *friend, _double(c), _radmin(c)],
                     "Hay otro router por delante del tuyo.")
    if why == "silent":
        return Guide("La sala de tu amigo no contesta",
                     "Tu PC ha llamado a su sala y nadie ha respondido.",
                     [Step("check", "Revisad la sala",
                           ["Tu amigo tiene que tener la sala <b>abierta</b> y no cerrar el launcher.",
                            "Pídele la <b>última</b> invitación: cambia con cada sala.",
                            "Si sigue igual, que pulse «¿Tu amigo no consigue entrar?» debajo de su "
                            "invitación."], "retry", "Volver a probar"),
                      _host_yourself(),
                      Step("radmin", "Último recurso: Radmin VPN",
                           ["Instaladlo los dos y entrad en la misma red de Radmin.",
                            "Que tu amigo cree la sala otra vez y elija «Radmin VPN».",
                            "Pega la invitación nueva."], "open_radmin",
                           "Instalar Radmin VPN" if c.radmin == "missing" else "Abrir Radmin VPN")],
                     "La sala de tu amigo no contesta.")
    if why == "needs_radmin":
        return Guide("Esta sala va por Radmin VPN",
                     "Tu amigo ha elegido Radmin VPN y tú no lo tienes conectado. Si creas tú la sala, "
                     "podéis usar la conexión automática y no instalar nada.",
                     [_host_yourself(),
                      Step("radmin", "Entra por Radmin VPN",
                           ["Pulsa el botón y enciende Radmin VPN (ON).",
                            "Únete a la red de tu amigo. Los datos están en el aviso que hay debajo de "
                            "la invitación.",
                            "Pulsa «Unirse y jugar»."], "open_radmin",
                           "Instalar Radmin VPN" if c.radmin == "missing" else "Abrir Radmin VPN")],
                     "La sala de tu amigo va por Radmin VPN.")
    if why == "friend_cant":
        steps = [Step("invite", "Pásale la invitación otra vez",
                      ["Cópiala y mándasela. Las de salas anteriores ya no valen.",
                       "Que la pegue entera en «Unirse a una sala».",
                       "Deja abiertos el launcher y la sala mientras lo intenta."],
                      "copy_invite", "Copiar invitación")]
        if not c.firewall:
            steps.append(Step("firewall", "Deja pasar la sala en Windows",
                              ["El cortafuegos de Windows no tiene el permiso de la sala.",
                               "Pulsa el botón y, cuando Windows pregunte, «Sí».",
                               "Dile a tu amigo que lo intente otra vez."],
                              "firewall", "Dar permiso"))
        if c.rule:
            same = (f"Mira la IP de Internet (WAN) en el estado del router: tiene que empezar por "
                    f"<b>{c.public_hint}</b>")
            rule = _port(c)
            steps.append(Step("rule", "Repasa la regla del router",
                              [_enter_router(c), "Comprueba que la regla tiene estos datos:", same],
                              "copy_invite", "Está bien, copiar invitación", rule.values, True,
                              extra=("shared_ip", "Sale otra IP")))
        return Guide("Tu amigo no consigue entrar",
                     "La sala está abierta en tu PC. Vamos a ver qué falla por el camino.",
                     [*steps, _friend(c), _radmin(c, "radmin_restart")], "")
    # "no_router", "refused" y cualquier otra
    if why == "no_router":
        title, short = "Tu router no abre la sala solo", "Tu router no deja abrir la sala."
        text = "No responde cuando el launcher le pide paso: tiene UPnP apagado o no lo tiene."
        second = _upnp(c)
    else:
        title, short = "Tu router ha dicho que no", "Tu router no ha querido abrir la sala."
        text = "El router responde, pero no ha dejado abrir el puerto de la sala."
        second = _restart(c)
    return Guide(title, text, [_auto(), *friend, second, _port(c), _radmin(c)], short)
