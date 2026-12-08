"""
Copie dans data/ les données dont l'agent a besoin, à partir du projet frequentation-idf :

    python scripts/export_donnees.py [chemin vers frequentation-idf]

- reseau.csv       validations par jour, réseau entier (2015 -> juin 2026)
- poles.csv        validations par jour des 10 grands pôles
- calendrier.csv   jours fériés, ponts, vacances scolaires (zone C), événements
- previsions.csv   prévisions du test (1er semestre 2026) : J+1 à J+7, fourchette 80 %, valeur réelle
- metriques.json   erreurs du modèle et des prévisions naïves sur ce test

Ces fichiers sont petits et versionnés : l'agent n'a pas besoin de frequentation-idf pour tourner.
"""
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data")
SOURCE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(ROOT), "frequentation-idf")


def lire_dashboard():
    with open(os.path.join(SOURCE, "web", "data.js"), encoding="utf-8") as f:
        s = f.read()
    return json.loads(s[s.index("{"):s.rindex("}") + 1])


def main():
    sys.path.insert(0, SOURCE)
    from calendrier import build_calendar  # noqa: E402 (code du projet source)

    os.makedirs(OUT, exist_ok=True)
    proc = os.path.join(SOURCE, "data", "processed")

    reseau = pd.read_csv(os.path.join(proc, "validations_reseau.csv"), parse_dates=["date"])
    reseau["validations"] = reseau["validations"].round().astype(int)
    reseau.to_csv(os.path.join(OUT, "reseau.csv"), index=False)

    poles = pd.read_csv(os.path.join(proc, "validations_poles.csv"), parse_dates=["date"])
    poles = poles.dropna(subset=["validations"])  # 11 jours sans donnée (2015-2016) : absents
    poles["validations"] = poles["validations"].round().astype(int)
    poles.to_csv(os.path.join(OUT, "poles.csv"), index=False)

    fin = reseau["date"].max()
    cal = build_calendar(pd.date_range(reseau["date"].min(), pd.Timestamp(fin.year, 12, 31)))
    cal = cal.drop(columns=["jour_semaine"])
    cal.index.name = "date"
    cal.to_csv(os.path.join(OUT, "calendrier.csv"))

    d = lire_dashboard()
    lignes, metriques = [], {}
    for perimetre in d["scopes"]:
        bloc = d["par_perimetre"][perimetre]
        metriques[perimetre] = bloc["metriques"]
        series = bloc["series"]
        for h in range(1, 8):
            s = series[str(h)]
            for i, date in enumerate(d["dates"]):
                if s["prevision"][i] is None:
                    continue
                lignes.append({"perimetre": perimetre, "date": date, "horizon": h,
                               "prevision": s["prevision"][i], "bas": s["bas"][i], "haut": s["haut"][i],
                               "reel": series["reel"][i]})
    pd.DataFrame(lignes).to_csv(os.path.join(OUT, "previsions.csv"), index=False)
    with open(os.path.join(OUT, "metriques.json"), "w", encoding="utf-8") as f:
        json.dump(metriques, f, ensure_ascii=False, indent=1)

    noms_poles = set(poles["pole"])
    manquants = set(d["scopes"][1:]) - noms_poles
    assert not manquants, f"pôles du dashboard absents de poles.csv : {manquants}"
    print(f"réseau : {len(reseau)} jours jusqu'au {fin:%d/%m/%Y} ; pôles : {sorted(noms_poles)}")
    print(f"prévisions de test : {len(lignes)} lignes ; calendrier : {len(cal)} jours")


if __name__ == "__main__":
    main()
