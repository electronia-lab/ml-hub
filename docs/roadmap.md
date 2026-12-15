# Feuille de route

## Fait
Entraînement en arrière-plan, tests sur données sales, validation des prédictions, suppression/renommage,
choix des colonnes, comparaison, pondération des classes, recherche d'hyperparamètres, importance des variables,
export / import en zip, comparaison par validation croisée,
dates (année / mois / jour de la semaine),
découpage chronologique, persistance des jobs, ménage depuis l'interface, relance et annulation des jobs, repérage des fuites de données, seuil de décision réglable, explication d'une prédiction, alerte de dérive, gradient boosting rapide, annulation immédiate, choix automatique de l'algorithme, version promue, réentraînement sur de nouvelles données, rapport imprimable, API simple, texte libre en mots-clés, régression logistique prête pour scikit-learn 1.14, gros CSV lus par morceaux, cache des modèles chargés, import Excel, historique des versions, signal des catégories très rares, lancement en conteneurs (Podman), base de données (SQLite ou PostgreSQL), API v1 documentée (OpenAPI), clés d'API, comptes et rôles, graphiques de performance, journal d'activité, export PNG des graphiques, modèles ensemblistes, client Python, exemples d'intégration dans la documentation interactive, comparaison de deux versions côte à côte, réentraînement planifié, alertes de dérive, webhooks, explication des lignes d'un fichier prédit, tableau de bord multi-modèles, commentaires sur les versions, limitation du débit de l'API, versions des datasets, tests A/B, import de modèles entraînés ailleurs, optimisation des hyperparamètres avec Optuna.

## À faire
- Hyperparamètres : chaque réglage du registre se règle déjà dans « Entraîner » (ou se cherche
  automatiquement) ; à compléter seulement si un réglage manque.

## Points de vigilance
- Régression logistique : le paramètre `C` (retiré dans scikit-learn 1.14) est désormais passé au modèle sous
  la forme `alpha = 1/C` ; l'interface et les fiches gardent `C`. Les modèles logistiques entraînés avant ce
  changement contiennent encore `C` : à réentraîner (bouton « Réentraîner… ») avant de passer à 1.14.
- Les modèles SVM entraînés avant la reprise utilisent `SVC(probability=True)` : à réentraîner avant de passer
  à scikit-learn 1.11, sinon leurs probabilités risquent de ne plus fonctionner.

## Pistes
Authentification (utile seulement hors usage local), export ONNX, fuites réparties sur plusieurs colonnes.
