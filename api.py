"""Atiende todos los /api/... con un solo archivo de datos: data/usuario.json"""
import base64
import gzip
import json
import os
import shutil
import struct
import threading
from datetime import datetime, timedelta, timezone

from sengoku_crypto import decode_request, encode_response

JST = timezone(timedelta(hours=9))
USUARIO = "data/usuario.json"
CANDADO = threading.Lock()


def leer(ruta, defecto=None):
    if defecto is not None and not os.path.exists(ruta):
        return defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def guardar(datos):
    with open(USUARIO + ".tmp", "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    os.replace(USUARIO + ".tmp", USUARIO)


def historias():
    """{chapterId: [episodios]} de la historia principal, desde data/all.bytes."""
    with gzip.open("data/all.bytes") as f:
        datos = f.read()
    pos, res = 0, {}

    def bloque():
        nonlocal pos
        largo = struct.unpack_from("<Q", datos, pos)[0]
        pos += 8 + largo
        return datos[pos - largo:pos]

    while pos < len(datos):
        nombre, contenido = bloque().decode(), bloque()
        if nombre.startswith("/story/main/artist/"):
            res[int(nombre.rsplit("/", 1)[1])] = json.loads(contenido)["data"]
    return res


def progreso(leidas):
    """Arma user_story_main: lo leido y lo que eso desbloquea."""
    res = []
    for capitulo, episodios in sorted(historias().items()):
        leidos, liberados = [], []
        for ep in episodios:
            # "2-1-ID" = haber leido ID; las otras condiciones se ignoran
            previas = [int(c.split("-")[2]) for c in (ep["releaseConditions"] or "").split("&")
                       if c.startswith("2-1-")]
            if ep["id"] in leidas:
                leidos.append(str(ep["id"]))
            if all(x in leidas for x in previas) and (previas or capitulo == 10100):
                liberados.append(str(ep["id"]))
        if liberados:
            res.append({
                "id": str(capitulo), "partId": capitulo // 100, "chapterId": capitulo,
                "readStoryIds": "|".join(leidos), "releasedStoryIds": "|".join(liberados),
                "favoriteStoryIds": "", "receivedMission": "",
            })
    return res


# ---- que cambia en los datos segun el pedido ----

def perfil(u, body):
    for campo in ("firstName", "lastName", "nickName", "introduction", "profileCards"):
        if body.get(campo):
            u["user"][campo] = body[campo]


def confirmar(u, body):
    lista = [c for c in u["user_confirm"] if c["type"] != body["type"]]
    lista.append({"id": body["type"], "type": body["type"], "data": body["data"]})
    u["user_confirm"] = lista


def leer_historia(u, body):
    leidas = {int(x) for c in u["user_story_main"]
              for x in c["readStoryIds"].split("|") if x}
    if body["episodeId"] in leidas:
        return  # releer no cambia nada (ni borra las side ya marcadas)
    u["user_story_main"] = progreso(leidas | {body["episodeId"]})


def empezar(u, body):
    u["_partida"] = body


def ganar(u, body):
    p = u.get("_partida")
    if not p:
        return
    estado = {"id": f'{p["chapterId"]}-{p["stageId"]}', "questType": 1,
              "questChapterId": p["chapterId"], "difficult": p["stageId"],
              "deckNo": p.get("deckNo", 1), "status": True}
    previos = [x for x in u.get("user_quest_status", []) if x["id"] != estado["id"]]
    u["user_quest_status"] = previos + [estado]
    clave = f'{p["version"] // 100000}-{p["stageId"]}'
    for c in u["user_music"]:
        if c["id"] == clave:
            c["highScore"] = max(c["highScore"], body["score"])
            c["maxCombo"] = max(c["maxCombo"], body["combo"])
            c["clearCount"] += 1
            c["isFullCombo"] = c["isFullCombo"] or body["isFullCombo"]
            c["isPerfectFullCombo"] = c["isPerfectFullCombo"] or body["isPerfectFullCombo"]


def mi_pagina(u, body):
    # el juego manda solo la pagina que cambio: se mezcla con las demas
    previo = u.get("mypage_setting", {"pageInfo": []})
    paginas = {p["myPageNo"]: p for p in previo["pageInfo"]}
    paginas.update({p["myPageNo"]: p for p in body["pageInfo"]})
    u["mypage_setting"] = {"pageInfo": [paginas[n] for n in sorted(paginas)],
                           "isRandom": body["isRandom"]}


def responder_talk(u, body):
    for t in u.get("user_talk", []):
        if t["talkId"] != body["talkId"]:
            continue
        t["status"] = body["status"]
        if body.get("imageIds"):
            t["imageIds"] = body["imageIds"]
        elegidas = [x for x in t["replyMessageIds"].split("|") if x]
        nueva = str(body.get("replyMessageId") or "")
        if nueva and nueva not in elegidas:
            t["replyMessageIds"] = "|".join(elegidas + [nueva])


def llenar_perfil(r, u):
    cartas = {x.split("_")[0] for x in u["user"]["profileCards"].split("|") if x}
    r["profile_user"] = u["user"]
    r["profile_user_card"] = [c for c in u["user_card"] if c["id"] in cartas]
    r["profileUserCardCount"] = len(u["user_card"])
    r["profile_user_member"] = u["user_member"]
    r["profile_user_music"] = u["user_music"]
    r["profile_user_story_main"] = u["user_story_main"]
    r["profile_counts"] = {"voice": 0, "story": 0, "events": 0,
                           "card": len(u["user_card"])}


def emblema(u, body):
    u["user"][f'emblem{body["index"]}'] = str(body["emblemId"])


def ajustes(u, body):
    u["user_setting"] = {"data": body["data"]}


# listas que solo tiene QuestEndResponse: si faltan, el juego las recibe nulas
FIN_DE_QUEST = ("user_quest_status", "releasedStoryIds", "user_present",
                "event_basic_user_point", "event_basic_quest_point",
                "event_chara_user_point", "event_chara_quest_point",
                "event_fes_user_point", "event_fes_quest_point")


def guardar_mazo(u, body):
    mazos = u.setdefault("user_deck", [])
    mazo = next((m for m in mazos if m["deckNo"] == body["deckNo"]), None)
    if mazo is None:  # mazo nuevo
        mazo = {"id": str(body["deckNo"]), "deckNo": body["deckNo"],
                "name": f'Deck {body["deckNo"]}'}
        mazos.append(mazo)
    for campo in ["name"] + [f"userCardId{i}" for i in range(1, 6)]:
        if campo in body:
            mazo[campo] = body[campo]


TALK_LEIDO, SALA_LEIDA = 2, 0


def borrar_cuenta(u, body):
    """Borra lo personal y deja todo el contenido desbloqueado."""
    ahora = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    shutil.copy(USUARIO, USUARIO + ".antes_de_borrar")
    for campo in ("nickName", "firstName", "lastName", "introduction",
                  "profileCards", "emblem1", "emblem2", "favoriteMemberGroup",
                  "favoriteMusic"):
        u["user"][campo] = ""
    u["user"].update({"birthday": ahora, "createdAt": ahora, "loginAt": ahora, "bgId": 0})
    for c in u["user_music"]:
        c.update({"highScore": 0, "maxCombo": 0, "clearCount": 0,
                  "isFullCombo": False, "isPerfectFullCombo": False})
    u["user_deck"] = [m for m in u.get("user_deck", []) if m["deckNo"] == 1]
    for clave in ("mypage_setting", "user_room", "user_room_page",
                  "user_quest_status", "user_gacha_count", "_partida"):
        u.pop(clave, None)


def completar_faltantes(u):
    """Voces y humi: se generan una sola vez a partir de data/all.bytes."""
    viejo = any(r["status"] == 2 for r in u.get("user_talk_room", []))
    if (u.get("user_member_voice") and u.get("user_talk")
            and u.get("user_member_personal") and not viejo):
        return
    from completar_tablas import AHORA, tabla, unir
    u["user_member_personal"] = [
        {"id": f'{m["memberId"]}-{d["id"]}', "memberId": m["memberId"], "personalId": d["id"]}
        for m in u["user_member"]
        for d in tabla(f'/member/personal/detail/{m["memberId"]}')]
    u["user_member_relationship"] = [
        {"id": str(r["id"]), "relationshipId": r["id"]}
        for r in tabla("/member/relationship")]
    u["user_member_voice"] = [
        {"id": str(v["id"]), "memberId": v["memberId"],
         "memberVoiceId": v["id"], "isFavorite": False}
        for v in tabla("/member/voice")]
    mensajes = tabla("/talk")
    u["user_talk"] = [
        {"id": str(t["id"]), "talkId": t["id"], "talkRoomId": t["roomId"],
         "talkGroupId": t["groupId"], "startAt": AHORA, "reservedAt": AHORA,
         "imageIds": "", "replyMessageIds": "", "status": TALK_LEIDO}
        for t in mensajes]
    u["user_talk_room"] = [
        {"id": str(r["id"]), "talkRoomId": r["id"], "status": SALA_LEIDA, "themeId": 0,
         "lastTalkId": max((t["id"] for t in mensajes if t["roomId"] == r["id"]), default=0)}
        for r in tabla("/talk/room")]
    iconos = tabla("/talk/icon")
    for m in u["user_member"]:  # foto de perfil de cada personaje en el chat
        propio = next((i["id"] for i in iconos if i["memberId"] == m["memberId"]), 0)
        m["talkIconId"] = m.get("talkIconId") or propio
    u["user_talk_item"] = [{
        "id": "1", "iconIds": unir(i["id"] for i in tabla("/talk/icon")),
        "themeIds": unir(i["id"] for i in tabla("/talk/theme"))}]


def tirar_gacha(u, body):
    from completar_tablas import AHORA
    from sorteo import opciones, tirar
    opcion = next(o for o in opciones(body["gachaId"]) if o["id"] == body["gachaDetailId"])
    premios = tirar(opcion)
    for p in premios:
        if p["type"] != 2:  # 2 = carta
            continue
        for carta in u["user_card"]:
            if carta["cardId"] == p["id"]:
                carta["totalCount"] += p["count"]
    u["_reward"] = [{
        "id": str(i), "type": p["type"], "masterId": p["id"], "number": p["count"],
        "reasonId": 0, "relationId": 0, "typeConverted": 0,
        "masterIdConverted": 0, "numberConverted": 0, "eventId": 0,
    } for i, p in enumerate(premios, 1)]
    clave = f'{body["gachaId"]}-{body["gachaDetailId"]}'
    cuentas = u.setdefault("user_gacha_count", [])
    cuenta = next((c for c in cuentas if c["id"] == clave), None)
    if cuenta is None:
        cuenta = {"id": clave, "gachaId": body["gachaId"], "freeDrawCount": 0,
                  "gachaDetailId": body["gachaDetailId"], "drawCount": 0}
        cuentas.append(cuenta)
    cuenta["drawCount"] += 1
    cuenta["resetAt"] = AHORA
    print("GACHA:", [(p["rarity"], p["id"]) for p in premios])


def guardar_room(u, body):
    if not u.get("user_room_page"):  # primera vez: se parte de los datos iniciales
        base = leer("data/extra/room_home_get.json", {})
        u["user_room"] = base.get("user_room", [])
        u["user_room_page"] = base.get("user_room_page", [])
    n = body["pageIndex"]
    pagina = next((p for p in u["user_room_page"] if p["pageIndex"] == n), None)
    if pagina is None:
        pagina = {"id": str(n), "pageIndex": n, "name": f"Room {n}",
                  "status": 1, "playerId": ""}
        u["user_room_page"].append(pagina)
    pagina["formations"] = body["formations"]
    pagina["lastFormedAt"] = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")


def buscar(lista, campo, valor):
    return next((x for x in lista or [] if x[campo] == valor), None)


def icono_chat(u, body):
    m = buscar(u["user_member"], "memberId", body["memberId"])
    if m:
        m["talkIconId"] = body["iconId"]


def tema_chat(u, body):
    sala = buscar(u.get("user_talk_room"), "talkRoomId", body["roomId"])
    if sala:
        sala["themeId"] = body["themeId"]


def carta_favorita(u, body):
    carta = buscar(u["user_card"], "id", body["userCardId"])
    if carta:
        carta["Favorite"] = body["favorite"]  # el juego manda el valor final


def historia_favorita(u, body):
    for lista, campo in (("user_story_event", "eventId"),
                         ("user_story_campaign", "campaignId"),
                         ("user_story_main", "chapterId")):
        if campo in body:
            break
    else:
        return
    entrada = buscar(u.get(lista), campo, body[campo])
    if not entrada:
        return
    ids = [x for x in entrada["favoriteStoryIds"].split("|") if x]
    historia = str(body["storyId"])
    ids = [x for x in ids if x != historia]
    if body["isFavorite"]:
        ids.append(historia)
    entrada["favoriteStoryIds"] = "|".join(ids)


def mejorar(u):
    """Cambios que se aplican una sola vez sobre datos ya creados."""
    if u.get("_mejoras"):
        return
    from completar_tablas import tabla, unir
    nivel = max(tabla("/user/level"), key=lambda x: x["id"])
    rango = max(tabla("/grade/group/rank"), key=lambda x: x["totalFan"])
    u["user"].update({"level": nivel["id"], "experience": nivel["totalExperience"],
                      "rank": rango["id"], "totalFan": rango["totalFan"]})
    for c in u.get("user_music_released", []):  # todas las versiones de cada cancion
        c["versions"] = unir(v["id"] for v in tabla(f'/music/detail/{c["musicId"]}/version'))
    u["_mejoras"] = 1


ACCIONES = {
    "talk/icon/update": icono_chat,
    "talk/theme/update": tema_chat,
    "card/favorite": carta_favorita,
    "story/main/favorite": historia_favorita,
    "story/event/favorite": historia_favorita,
    "story/campaign/favorite": historia_favorita,
    "room/home/save_formations": guardar_room,
    "gacha/draw": tirar_gacha,
    "user/delete": borrar_cuenta,
    "talk/update": responder_talk,
    "emblem/update": emblema,
    "user/setting/save": ajustes,
    "concierge/mypage/update": mi_pagina,
    "profile/edit/card": perfil,
    "session/create": perfil,
    "confirm/update": confirmar,
    "story/main/read": leer_historia,
    "quest/main/start": empezar,
    "quest/main/success": ganar,
}


def responder(path, raw):
    ruta = path.split("/api/", 1)[1].strip("/")
    prefix, common, body = decode_request(raw)
    print("PEDIDO:", ruta, body)
    ahora = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")

    with CANDADO:
        usuario = leer(USUARIO)
        if ruta in ACCIONES:
            ACCIONES[ruta](usuario, body)
        elif ruta.startswith("profile/") and ruta != "profile/info":
            usuario["user"].update({k: v for k, v in body.items()
                                    if k in usuario["user"] and k not in ("id", "playerId")})
        elif "userCardId1" in body:
            guardar_mazo(usuario, body)
        completar_faltantes(usuario)
        mejorar(usuario)
        guardar(usuario)

    respuesta = {k: v for k, v in usuario.items() if not k.startswith("_")}
    mensajes = respuesta.pop("user_talk", [])
    if ruta.startswith("talk/"):  # solo las pantallas de humi los necesitan
        sala = body.get("talkRoomId")
        respuesta["user_talk"] = [t for t in mensajes
                                  if not sala or t["talkRoomId"] == sala]
    # campos propios de cada endpoint (opcional)
    for k, v in leer(f'data/extra/{ruta.replace("/", "_")}.json', {}).items():
        respuesta.setdefault(k, v)
    if ruta in ("quest/main/success", "quest/main/failure"):
        for clave in FIN_DE_QUEST:
            respuesta.setdefault(clave, [])
    if ruta == "quest/main/success":
        # la pantalla de resultados espera SOLO las cartas del mazo usado
        numero = usuario.get("_partida", {}).get("deckNo", 1)
        mazo = next((m for m in usuario["user_deck"] if m["deckNo"] == numero), {})
        por_id = {c["id"]: c for c in usuario["user_card"]}
        ids = [str(mazo.get(f"userCardId{i}", "")) for i in range(1, 6)]
        respuesta["user_card"] = [por_id[i] for i in ids if i in por_id]
    if ruta == "gacha/draw":
        respuesta["reward"] = usuario["_reward"]
        respuesta["deleted_user_ticket_ids"] = []
    if ruta == "profile/info":
        llenar_perfil(respuesta, usuario)

    comunes = {
        "r": 0,
        "authorizationKey": base64.b64encode(b"a" * 32).decode(),
        "sessionKey": base64.b64encode(b"s" * 32).decode(),
        "signature": "",
        "ed": "",
        "t": ahora,
    }
    return encode_response(prefix, common["deviceId"], respuesta, comunes)


if __name__ == "__main__":  # python api.py -> cuenta vacia en data/usuario.nuevo.json
    datos = leer(USUARIO)
    borrar_cuenta(datos, {})
    with open("data/usuario.nuevo.json", "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    print("Creado data/usuario.nuevo.json")
