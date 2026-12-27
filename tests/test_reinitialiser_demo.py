"""Outil de remise à zéro de la démonstration : il vide les factures, et rien d'autre."""

import json
import pathlib
from datetime import date

from sqlalchemy import func, select

from moteur.approbation import REGLES_DEMO, publier
from moteur.base import Evenement, FactureEnBase, ReglesApprobation, Tache
from moteur.extraction_llm import ResultatExtraction
from moteur.modeles import Facture
from moteur.workflow import valider
from outils import reinitialiser_demo

FACTURES = pathlib.Path(__file__).resolve().parent.parent / "factures"
ATTENDU = json.loads((FACTURES / "attendu.json").read_text(encoding="utf-8"))
PETITE = "facture-F26-1193.pdf"
LECTURE = {"extracteur": lambda texte: ResultatExtraction(Facture.model_validate(ATTENDU[PETITE]["facture"]), 0.1, "test", "faux"), "aujourd_hui": date(2026, 11, 14)}


def nombre(session, table) -> int:
    return session.scalar(select(func.count()).select_from(table))


def un_dossier(tmp_path) -> pathlib.Path:
    dossier = tmp_path / "a-deposer"
    dossier.mkdir()
    (dossier / PETITE).write_bytes((FACTURES / PETITE).read_bytes())
    (dossier / "notes.txt").write_text("pas une facture")
    return dossier


def test_deposer_lit_les_factures_et_range_leur_pdf(session, tmp_path):
    fichiers = tmp_path / "fichiers"

    resultats = reinitialiser_demo.deposer(session, un_dossier(tmp_path), fichiers, **LECTURE)

    assert resultats == [(PETITE, "a_valider")]  # le fichier texte est ignoré
    assert len(list(fichiers.glob("*.pdf"))) == 1


def test_vider_supprime_les_factures_et_garde_le_circuit(session, tmp_path):
    fichiers, exports = tmp_path / "fichiers", tmp_path / "exports"
    exports.mkdir()
    (exports / "ecriture.csv").write_text("x")
    publier(session, REGLES_DEMO, "Moussa")
    reinitialiser_demo.deposer(session, un_dossier(tmp_path), fichiers, **LECTURE)
    valider(session, session.scalars(select(FactureEnBase)).one().id, "Claire")

    avant = reinitialiser_demo.compter(session, fichiers, exports)
    supprimes = reinitialiser_demo.vider(session, fichiers, exports)

    assert avant == supprimes
    assert (supprimes["factures"], supprimes["approbations"], supprimes["fichiers rangés"], supprimes["fichiers d'export"]) == (1, 1, 1, 1)
    assert [nombre(session, table) for table in (FactureEnBase, Evenement, Tache)] == [0, 0, 0]
    assert list(fichiers.iterdir()) == [] and list(exports.iterdir()) == []
    assert nombre(session, ReglesApprobation) == 1  # le circuit publié reste


def test_compter_ne_supprime_rien(session, tmp_path):
    fichiers = tmp_path / "fichiers"
    reinitialiser_demo.deposer(session, un_dossier(tmp_path), fichiers, **LECTURE)

    reinitialiser_demo.compter(session, fichiers, tmp_path / "absent")

    assert nombre(session, FactureEnBase) == 1 and len(list(fichiers.iterdir())) == 1
