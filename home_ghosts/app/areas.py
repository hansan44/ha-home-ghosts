"""Which area an entity belongs to, and which switches are lamps. Standard library only."""
from __future__ import annotations

import re


def _words(text):
    return " " + " ".join(re.findall(r"[^\W_]+", str(text or "").casefold())) + " "


# Many homes have relays behind their wall switches, which are switch entities. But so are settings and sockets.
_SETTING = re.compile(r"automat|adapti[vo]|modus|\bmode\b|sensor|motion|beweg|disturb|stören|shuffle|repeat|zufall|wiederhol|bluetooth|w-?lan|wi-?fi|internet|firmware|update|reset|restart|neustart"
                      r"|child.?lock|kindersicherung|notif|benachrichtig|enable|aktivier|schedule|zeitplan|alarm|siren|status|\bled\b|indicator|record|aufnahme|privacy|backup|scene|szene"
                      # French, Spanish, Italian, Dutch
                      r"|\bmodo\b|modalit|capteur|mouvement|movim|aléatoire|aleatori|casuale|willekeurig|répéter|repetir|ripeti|herhal|mise à jour|actualiz|aggiorna|bijwerk|redémarr|reinici|riavvi|herstart"
                      r"|verrouillage enfant|bloqueo infantil|blocco bambini|kinderslot|meldingen|activer|activar|attiva\b|inschakel|horaire|horario|\borario|tijdschema|sirène|\bestado\b|\bstato\b|sauvegarde"
                      r"|copia de seguridad|scène|escena|\bscena", re.I)
_LAMP = re.compile(r"licht(?![^\W\d_])|lampe|leuchte|\b(lights?|lamps?|luminaires?|lumi[èe]res?|éclairage|luz|luces|iluminación|l[áa]mparas?|luc[ei]|bombillas?|ampoules?|lampad\w+|illuminazione|verlichting)\b", re.I)
_DEVICE = re.compile(r"steckdose|outlet|socket|\bplug|stecker|wasch|trockner|spül|kühl|gefrier|fridge|freezer|wash|dryer|ofen\b|\boven|\bherd|kaffee|coffee|pump|heiz|heat|boiler|lüft|ventil|\bfan\b|\btv\b|fernseh|television"
                     r"|drucker|printer|router|server|\bnas\b|\bpc\b|computer|laptop|monitor|\blade|charg|wallbox|batter|akku|solar|inverter|wechselrichter|schloss|\block|\btür|\bdoor|\btor\b|garagentor|\bgate|klingel|doorbell"
                     r"|rolll?a|shutter|blind|cover|kamera|camera|echo|sonos|speaker|lautsprecher|vacuum|saug|robot|bewässer|irrigation|sprinkler|netzwerk|network|klima|aircon"
                     # French, Spanish, Italian, Dutch
                     r"|\bprises?\b|enchufe|\bpres[ae]\b|stopcontact|lave-|sèche|frigo|réfrig|congél|\bfour\b|cafeti|\bcafé|pompe|chauff|imprimante|serrure|\bporte\b|portail|sonnette|\bvolets?\b|caméra|haut-parleur|\benceinte|aspirateur|\barros|\bclim"
                     r"|lavadora|lavavajillas|secadora|nevera|congelador|\bhorno|bomba|calefac|calentador|impresora|cerradura|puerta|timbre|persiana|cámara|altavoz|aspirador|riego"
                     r"|lavatrice|lavastoviglie|asciugatrice|congelatore|\bforno|caffè|caldaia|riscald|scaldabagno|stampante|serratura|\bporta\b|cancello|campanello|tapparell|telecamera|altoparlant|aspirapolvere|irrigazione"
                     r"|vaatwas|\bdroger|wasmachine|koelkast|vriezer|koffie|\bpomp|verwarm|ketel|\bslot\b|\bdeur|\bpoort|deurbel|rolluik|luidspreker|stofzuiger|sproei|televis|\btélé\b", re.I)
_SOFTWARE = {"adaptive_lighting", "alexa_media", "alexa_devices", "browser_mod", "fritz", "unifi", "unifiprotect", "pi_hole", "adguard", "music_assistant", "sonos", "hacs", "scheduler"}


def lamp_likeness(entity, state, entry, device=None):
    """2: a lamp; 1: a switch that may be one; 0: a socket, an appliance or a setting."""
    if entity.startswith("light."):
        return 2
    attributes = state.get("attributes") or {}
    name = f"{attributes.get('friendly_name') or ''} {entity.partition('.')[2].replace('_', ' ')}"
    if entry.get("platform") in _SOFTWARE or _SETTING.search(name):
        return 0
    if _LAMP.search(name):
        return 2
    return 0 if attributes.get("device_class") == "outlet" or (device or {}).get("entry_type") == "service" or _DEVICE.search(name) else 1


def finder(states, entities, devices, areas):
    """Returns entity_id -> area_id. Many homes have not assigned everything, so there are fallbacks: the common area of
    the members of a group, then an area whose name is part of the name of the entity."""
    known = {a["area_id"] for a in areas}
    names = []
    for a in areas:
        for name in (a.get("name"), *(a.get("aliases") or ())):
            if len(_words(name)) > 4:          # at least three letters
                names.append((_words(name), a["area_id"]))
    names.sort(key=lambda n: -len(n[0]))       # "Bathroom upstairs" before "Bathroom"

    def assigned(entity, seen=()):
        entry = entities.get(entity) or {}
        area = entry.get("area_id") or (devices.get(entry.get("device_id")) or {}).get("area_id")
        if area in known:
            return area
        members = ((states.get(entity) or {}).get("attributes") or {}).get("entity_id")
        if isinstance(members, (list, tuple)) and entity not in seen and len(seen) < 5:
            found = {assigned(m, (*seen, entity)) for m in members if isinstance(m, str)}
            if len(found) == 1:
                return found.pop()
        return None

    def area_of(entity):
        if area := assigned(entity):
            return area
        if entity.startswith("switch.") and not lamp_likeness(entity, states.get(entity) or {}, entities.get(entity) or {}, devices.get((entities.get(entity) or {}).get("device_id"))):
            return None
        name = _words(((states.get(entity) or {}).get("attributes") or {}).get("friendly_name"))
        return next((area for words, area in names if words in name), None)

    return area_of
