# Fiche d'un modèle (`card.json`)

Enregistrée en base de données (table `model_versions`, colonne `card`), avec une copie `card.json` à côté
de `model.joblib` dans `storage/models/<nom>/v<N>/` (c'est aussi le fichier de l'export zip).

| Champ | Contenu |
|---|---|
| `name`, `version`, `created_at`, `dataset` | identité du modèle |
| `external` | modèle entraîné ailleurs (`algorithm` vaut alors `external`) : `{file, class, evaluated_on, rows}` ; métriques calculées sur `rows` lignes du dataset `evaluated_on`, `n_train` à 0. Absent sinon |
| `dataset_sha256`, `dataset_bytes` | empreinte SHA-256 et taille du fichier exact d'entraînement, gardé dans `datasets/.versions/<empreinte>.csv`. Absents pour un modèle entraîné avant cette fonction |
| `algorithm`, `task`, `target` | algorithme, `classification` ou `regression`, colonne prédite |
| `params` | paramètres utilisés (ceux retenus par la recherche, le cas échéant) ; pour un ensemble (`algorithm: "ensemble"`) : `{members: [{algorithm, label, params}]}` |
| `balance_classes` | classes pondérées ou non |
| `retrained_from` | `{name, version, dataset, schedule?}` : version dont les réglages ont été repris (`POST /api/v1/models/{name}/{version}/retrain`) ; `schedule` : numéro de la planification qui a lancé le réentraînement. Absent sinon |
| `created_by` | nom du compte qui a lancé l'entraînement (quand `MLHUB_AUTH` est activé). Absent sinon |
| `promoted` | calculé à la lecture (`GET /api/v1/models`, `GET /api/v1/models/{name}/{version}`), jamais écrit dans `card.json` : `true` pour la version promue du modèle |
| `ensemble` | `null`, ou pour un ensemble `{voting, members: [{algorithm, label, params, …scores}]}` : `voting` vaut `soft` (moyenne des probabilités), `hard` (vote majoritaire, si un membre n'a pas de probabilités) ou `average` (régression) ; scores de chaque membre sur le jeu de test, pour information : `accuracy`, `f1` ou `r2`, `rmse`. Absent sur les modèles antérieurs |
| `auto_selection` | `null`, ou `{scoring, cv, chosen, results: [{algorithm, label, mean, std, seconds} ou {algorithm, label, skipped}]}` quand l'algorithme a été choisi automatiquement ; `results` va du meilleur au moins bon, les écartés à la fin. Absent sur les modèles antérieurs |
| `search` | `null`, ou `{method, n_iter, cv, scoring, n_fits, best_params, cv_mean, cv_std, top[]}` ; `method` : `random` (absent sur les modèles antérieurs) ou `optuna`. Avec `optuna`, en plus : `sampler` (`TPE`), `n_trials`, `n_complete`, `n_failed` (essais en échec), `baseline_params`, `baseline_cv_mean`, `baseline_cv_std` (paramètres du formulaire et leur score), `gain` (amélioration du meilleur score sur le score de départ, ≥ 0 : R² gagné en régression par défaut), `kept_baseline` (aucun essai n'a fait mieux), `seconds`, `history` (meilleur score après chaque essai). `n_fits` compte aussi l'évaluation de départ. Scores en validation croisée sur l'entraînement, erreurs en positif |
| `features` | colonnes attendues : `numeric` (`min`, `max`, `median`), `categorical` (`values`, `values_complete`) ou `date` (`min`, `max` au format AAAA-MM-JJ, `dayfirst`, `example`, `parts`) ou `text` (texte libre lu en mots-clés : `example`) |
| `ignored_columns` | colonnes écartées, avec la raison |
| `split` | `{method: "random"}` ou `{method: "chronological", time_column, train_period, test_period, n_dropped, warning?}` ; `warning` si la période de test n'a pas toutes les classes (absent sur les modèles antérieurs) |
| `n_train`, `n_test`, `test_size`, `train_seconds` | taille des jeux, durée de l'entraînement (recherche comprise) |
| `metrics` | voir ci-dessous |
| `imported_from` | modèles importés seulement : `{name, version, created_at, imported_at}` d'origine |
| `feature_importance` | `null`, ou `{method, scoring, n_repeats, n_rows, items[]}` : voir ci-dessous |
| `threshold` | `null` (seuil standard de 50 %), ou `{method, positive_class, value, min_recall?, fn_cost?, cv: {precision, recall, n_rows, n_folds}, cv_at_default: {precision, recall}, curve: [{threshold, precision, recall}], warning?}` : voir `algorithms.md`. `cv` et `curve` viennent de la validation croisée du jeu d'entraînement. Absent sur les modèles antérieurs |
| `distribution` | répartition de chaque colonne sur le jeu d'entraînement, pour repérer une dérive : `{colonne: {type: "numeric", edges, props, missing}}` (déciles), `{type: "categorical", props: {valeur: part}, other, missing}` ou `{type: "date", missing}` / `{type: "text", missing}` (seule la part de vides est suivie). Absent sur les modèles antérieurs |
| `plots` | données des graphiques, calculées sur le jeu de test (affichage seulement, rien n'est choisi avec). Classification avec probabilités : `{roc: [{label, auc, points}], pr: [{label, average_precision, base_rate, points}], n_classes, truncated}`, une courbe par classe contre les autres (en binaire, la seconde classe seulement ; 8 classes au plus), `points` = `[[x, y], ...]` (60 au plus ; ROC : fausses alertes, détection ; PR : rappel croissant, précision). Régression : `{scatter: [[réel, prédit], ...], n_points, residuals: {edges, counts, mean}}` (300 points tirés au hasard au plus, histogramme de 20 classes de l'erreur réel − prédit). `null` si le modèle n'a pas de probabilités ou si le calcul échoue ; absent sur les modèles antérieurs |
| `leakage` | `{metric, threshold, suspects: [{name, score}], skipped?}` : colonnes utilisées qui, seules, donnent presque la réponse (voir `algorithms.md`). Liste vide si rien de suspect ; absent sur les modèles antérieurs |

## Métriques

Toutes sont calculées sur le **jeu de test**.

Classification :
- `accuracy` : part de prédictions correctes. Trompeuse si une classe domine.
- `balanced_accuracy` : moyenne du rappel de chaque classe.
- `precision`, `recall`, `f1` : moyennes pondérées par le nombre d'exemples de chaque classe.
- `roc_auc` : 0,5 = hasard, 1 = parfait (absente si le modèle n'a pas de probabilités).
- `per_class` : précision, rappel, F1 et nombre d'exemples de chaque classe.
- `confusion_matrix` : `labels` et `values` (réel en ligne, prédit en colonne).
- `majority_baseline` : accuracy d'un modèle qui répond toujours la classe la plus fréquente.

Régression :
- `r2` : 1 = parfait, 0 = pas mieux que prédire la moyenne.
- `rmse`, `mae` : erreurs en unités de la cible ; le RMSE pénalise davantage les grosses erreurs.

## Importance des variables (`feature_importance`)

Calculée à la fin de l'entraînement **sur le jeu de test**, par permutation : on mélange les valeurs d'une
colonne et on mesure la baisse du score (`scoring` : `accuracy`, `balanced_accuracy` si les classes sont
pondérées, ou `r2` en régression), `n_repeats` fois. Elle ne sert à choisir aucun paramètre.

- `items` : une entrée par colonne attendue, `{name, mean, std}`, triée de la plus importante à la moins importante.
  `mean` est la baisse moyenne du score ; proche de 0 (ou négative) = le modèle ne s'en sert pas.
- `n_rows` : lignes utilisées (le jeu de test, échantillonné à 2 000 lignes au plus).
- Deux colonnes très liées (ex. surface et nombre de pièces) se partagent l'importance : chacune peut paraître
  faible alors que l'information compte.
- `null` si le calcul a échoué (l'entraînement est conservé).

## Compatibilité
Les modèles entraînés avant l'ajout d'un champ ne l'ont pas : le front affiche « — ». Pour l'obtenir,
réentraîne le modèle.
