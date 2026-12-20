"""Tests du vérificateur de chiffres."""
import pytest

from app.verification import chiffres_non_verifies, nombres_ecrits, valeurs_sources


@pytest.mark.parametrize("texte,valeur", [
    ("5 911 396 validations", 5911396), ("5 911 396", 5911396), ("5,9 millions", 5.9e6),
    ("2,86 M", 2.86e6), ("+17,6 %", 17.6), ("-19,5 %", 19.5), ("1,2 milliard", 1.2e9), ("163581", 163581),
])
def test_lecture_des_nombres(texte, valeur):
    (_, lu, _), = nombres_ecrits(texte)
    assert abs(abs(lu) - valeur) < 1e-6


def test_annees_dates_et_petits_entiers_ignores():
    assert nombres_ecrits("En 2025, le 2026-05-01, le 01/05/2026, à J+7, les 3 jours et 10 pôles") == []


def test_dates_avec_espaces_ignorees_mais_pas_les_grands_nombres():
    assert nombres_ecrits("la journée du 21 06 2025, puis le 01 / 01 / 2019") == []
    assert [v for _, v, _ in nombres_ecrits("21 062 025 validations, 12 112 025 ensuite")] == [21062025, 12112025]


@pytest.mark.parametrize("ecrit", ["2 860 496", "2,86 millions", "2,9 millions", "près de 3 millions", "-19,5 %",
                                   "environ 20 %", "695 000 de moins"])
def test_arrondis_acceptes(ecrit):
    sources = {2860496.0, 19.5, 694968.0}
    assert chiffres_non_verifies(ecrit, sources) == []


@pytest.mark.parametrize("ecrit", ["2,8 millions", "2 860 497", "2,46 M", "-29,3 %", "25 %"])
def test_chiffres_inventes_reperes(ecrit):
    sources = {2860496.0, 2470887.0, 19.5}
    assert chiffres_non_verifies(ecrit, sources) == [ecrit]


def test_sources_imbriquees():
    resultat = {"total": 10, "detail": [{"validations": 123456}, {"note": "environ 90 000 par jour"}], "ok": True}
    assert valeurs_sources(resultat) >= {10.0, 123456.0, 90000.0}
