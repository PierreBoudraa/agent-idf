"""Tests des outils : les valeurs attendues sont recalculées directement depuis les CSV."""
import pandas as pd
import pytest

from app import outils

RESEAU = pd.read_csv("data/reseau.csv", parse_dates=["date"]).set_index("date")["validations"]
POLES = pd.read_csv("data/poles.csv", parse_dates=["date"])


def pole(nom):
    return POLES[POLES.pole == nom].set_index("date")["validations"]


@pytest.mark.parametrize("ecrit,attendu", [
    ("Réseau entier", "Réseau entier"), ("reseau", "Réseau entier"), ("", "Réseau entier"),
    ("chatelet", "Châtelet - Les Halles"), ("Châtelet-Les Halles", "Châtelet - Les Halles"),
    ("la defense", "La Défense"), ("GARE DE L'EST", "Gare de l'Est"), ("Saint Lazare", "Saint-Lazare"),
    ("St Michel", "Saint-Michel Notre-Dame"), ("republique", "République"),
])
def test_noms_de_perimetre_approximatifs(ecrit, attendu):
    assert outils.perimetre_valide(ecrit) == attendu


def test_perimetre_inconnu_donne_la_liste():
    r = outils.executer("validations", {"perimetre": "Nation", "debut": "2025"})
    assert "Nation" in r["erreur"] and "Gare du Nord" in r["erreur"]


@pytest.mark.parametrize("texte,fin,attendu", [
    ("2025", False, "2025-01-01"), ("2025", True, "2025-12-31"),
    ("2024-02", True, "2024-02-29"), ("2025-05-08", False, "2025-05-08"),
])
def test_dates_partielles(texte, fin, attendu):
    assert outils.date_valide(texte, fin=fin) == pd.Timestamp(attendu)


def test_moyenne_annuelle_du_reseau():
    r = outils.validations("Réseau entier", "2025", "2025", "annee")
    attendu = RESEAU.loc["2025"]
    assert r["total"] == attendu.sum()
    assert r["moyenne_par_jour"] == round(attendu.mean())
    assert r["jours_avec_donnees"] == 365 and "jours_manquants" not in r


def test_detail_omis_sur_une_longue_periode_mais_moyenne_donnee():
    r = outils.validations("Réseau entier", "2024", "2025", "jour")
    assert "detail" not in r and "detail_omis" in r
    assert r["moyenne_par_jour"] == round(RESEAU.loc["2024":"2025"].mean())


def test_detail_par_jour_avec_le_calendrier():
    r = outils.validations("Châtelet", "2025-05-01", "2025-05-02", "jour")
    assert [j["calendrier"] for j in r["detail"]] == ["férié (Fête du Travail)", "pont"]
    assert r["detail"][0]["jour"] == "jeudi"


def test_jours_manquants_signales():
    r = outils.validations("Bastille", "2015-03-01", "2015-03-31", "mois")
    assert r["jours_manquants"] >= 1


def test_periode_hors_donnees():
    assert "erreur" in outils.executer("validations", {"perimetre": "reseau", "debut": "2027", "fin": "2027", "pas": "mois"})
    # une période qui déborde est ramenée aux données disponibles
    r = outils.validations("reseau", "2026-06-01", "2026-12-31", "mois")
    assert r["periode"]["fin"] == "2026-06-30"


def test_jours_extremes():
    r = outils.jours_extremes("reseau", "2025", "2025", "max", 3)
    assert [j["validations"] for j in r["jours"]] == list(RESEAU.loc["2025"].nlargest(3))
    r = outils.jours_extremes("reseau", "2025", "2025", "min", 5, jours_ouvres_seulement=True)
    for j in r["jours"]:
        assert j["jour"] not in ("samedi", "dimanche")
        assert "férié" not in j.get("calendrier", "") and "pont" not in j.get("calendrier", "")


def test_comparer_periodes():
    r = outils.comparer_periodes("La Défense", "2019", "2019", "2025", "2025")
    s = pole("La Défense")
    attendu = round((s.loc["2025"].mean() / s.loc["2019"].mean() - 1) * 100, 1)
    assert r["evolution_moyenne_par_jour_pct"] == attendu


def test_tickets_papier_signales_entre_deux_annees():
    signale = lambda r: any("tickets papier" in a for a in r.get("avertissements", []))
    assert signale(outils.comparer_periodes("reseau", "2019", "2019", "2025", "2025"))
    assert signale(outils.classement_poles("2025", "2025", "2024", "2024"))
    assert signale(outils.jours_extremes("reseau"))
    assert not signale(outils.validations("reseau", "2024", "2024", "mois"))
    assert not signale(outils.comparer_periodes("reseau", "2025-12-22", "2025-12-28", "2026-01-05", "2026-01-11"))


def test_periode_incomplete_signalee():
    coupee = lambda r: sum("Période incomplète" in a for a in r.get("avertissements", []))
    assert coupee(outils.comparer_periodes("reseau", "2025", "2025", "2026", "2026")) == 1
    assert coupee(outils.classement_poles("2026", "2026", "2025", "2025")) == 1
    assert coupee(outils.comparer_periodes("reseau", "2025-01", "2025-06", "2026-01", "2026-06")) == 0


def test_rupture_gare_du_nord_signalee():
    r = outils.comparer_periodes("Gare du Nord", "2025-01", "2025-06", "2026-01", "2026-06")
    assert any("Gare du Nord" in a for a in r["avertissements"])
    # pas d'avertissement si les deux périodes sont du même côté de la rupture
    r = outils.comparer_periodes("Gare du Nord", "2026-01", "2026-03", "2026-04", "2026-06")
    assert "avertissements" not in r


def test_covid_signale():
    r = outils.validations("reseau", "2020", "2020", "mois")
    assert any("Covid" in a for a in r["avertissements"])


def test_classement_poles_par_evolution():
    r = outils.classement_poles("2025", "2025", "2024", "2024")
    evolutions = [p["evolution_pct"] for p in r["poles"]]
    assert evolutions == sorted(evolutions, reverse=True) and len(evolutions) == 10


def test_infos_calendrier():
    r = outils.infos_calendrier("2025-12-25")
    assert "Noël" in r["calendrier"]
    r = outils.infos_calendrier("2026-01", "2026-06")
    assert "2026-05-01" in [f["date"] for f in r["feries"]]
    assert [v["nom"] for v in r["vacances_scolaires_zone_c"]][:2] == ["Vacances de Noël", "Vacances d'Hiver"]


def test_prevision():
    r = outils.prevision("Gare de Lyon", "2026-05-01", 3)
    assert r["prevision"] > 0 and r["fourchette_80pct"][0] <= r["prevision"] <= r["fourchette_80pct"][1]
    assert "férié" in r["calendrier"]
    assert "erreur" in outils.executer("prevision", {"date": "2026-12-09"})
    assert "erreur" in outils.executer("prevision", {"date": "2026-03-03", "horizon": 9})


def test_performance_modele():
    r = outils.performance_modele("Réseau entier")
    assert r["modele"] == 3.81 and r["naif_meme_jour_semaine_precedente"] == 8.19


def test_executer_ne_leve_jamais():
    assert "erreur" in outils.executer("inexistant", {})
    assert "erreur" in outils.executer("validations", "pas du json")
    assert "erreur" in outils.executer("validations", {"argument_inconnu": 1})
    assert "erreur" in outils.executer("validations", {"perimetre": "reseau", "debut": "hier"})


def test_schemas_coherents_avec_les_fonctions():
    import inspect
    for schema in outils.SCHEMAS:
        f = schema["function"]
        params = inspect.signature(outils.FONCTIONS[f["name"]]).parameters
        assert set(f["parameters"]["properties"]) <= set(params), f["name"]
        assert set(f["parameters"]["required"]) <= set(f["parameters"]["properties"]), f["name"]


@pytest.mark.parametrize("debut,fin,attendu", [
    ("2025-01-01", "2025-12-31", "2025"), ("2026-01-01", "2026-06-30", "1er semestre 2026"),
    ("2026-03-01", "2026-03-31", "mars 2026"), ("2025-03-01", "2025-05-31", "de mars à mai 2025"),
    ("2024-07-26", "2024-08-11", "du 26/07/2024 au 11/08/2024"), ("2025-06-21", "2025-06-21", "le 21/06/2025"),
])
def test_libelle_des_periodes(debut, fin, attendu):
    assert outils.libelle(pd.Timestamp(debut), pd.Timestamp(fin)) == attendu


def test_lecture_des_comparaisons():
    assert outils.classement_poles("2025", "2025", "2024", "2024")["lecture"].endswith("2025 comparé à 2024")
    assert outils.comparer_periodes("reseau", "2019", "2019", "2025", "2025")["lecture"].endswith("2025 comparé à 2019")


@pytest.mark.parametrize("a,b,attendu", [
    ("2025", "2024", "2025 comparé à 2024"),
    ("2025", "du 01/01/2015 au 31/12/2024", "2025 comparé à la période du 01/01/2015 au 31/12/2024"),
    ("le 21/06/2026", "le 21/06/2025", "le 21/06/2026 comparé au 21/06/2025"),
])
def test_comparaison_lisible(a, b, attendu):
    assert outils.comparaison(a, b) == attendu


def test_comparaison_toujours_de_l_ancien_au_recent():
    """Si le modèle inverse les deux périodes, le signe de l'évolution reste juste."""
    endroit = outils.comparer_periodes("La Défense", "2019", "2019", "2025", "2025")
    assert outils.comparer_periodes("La Défense", "2025", "2025", "2019", "2019") == endroit
    assert endroit["evolution_moyenne_par_jour_pct"] > 0 and endroit["sens"] == "hausse"
    assert outils.classement_poles("2024", "2024", "2025", "2025") == outils.classement_poles("2025", "2025", "2024", "2024")
