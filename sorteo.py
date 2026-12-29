"""Sorteo de gacha con las probabilidades de data/all.bytes."""
import random

from completar_tablas import TABLAS, tabla


def opciones(gacha_id):
    """Los botones de una gacha (1 tirada, 10 tiradas, etc.)."""
    return [o for n in TABLAS
            if n.startswith("/gacha/") and n.endswith(f"/{gacha_id}")
            and n.split("/")[2] not in ("bundle", "description", "odds")
            for o in tabla(n)]


def sacar(bundle):
    rarezas = tabla(f"/gacha/odds/rarity/{bundle}")
    rareza = random.choices(rarezas, [r["rate"] for r in rarezas])[0]["rarity"]
    premios = [p for p in tabla(f"/gacha/odds/reward/{bundle}") if p["rarity"] == rareza]
    premio = random.choices(premios, [p["pickupMultiplier"] for p in premios])[0]
    tipo, item, cantidad = premio["rewards"].split("-")
    return {"rarity": rareza, "type": int(tipo), "id": int(item), "count": int(cantidad)}


def tirar(opcion):
    """La ultima de la tanda usa el bundle garantizado, si la opcion tiene."""
    res = []
    for i in range(opcion["times"]):
        ultima = i == opcion["times"] - 1 and opcion["specialBundleId"]
        res.append(sacar(opcion["specialBundleId"] if ultima else opcion["bundleId"]))
    return res
