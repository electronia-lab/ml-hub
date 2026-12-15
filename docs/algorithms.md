# Algorithmes disponibles

| Identifiant | Classification | Régression | Pondération des classes | Recherche automatique |
|---|---|---|---|---|
| `random_forest` | oui | oui | oui | oui |
| `gradient_boosting` | oui | oui | oui (poids d'échantillons) | oui |
| `hist_gradient_boosting` | oui | oui | oui | oui |
| `decision_tree` | oui | oui | oui | oui |
| `knn` | oui | oui | non | oui |
| `logistic_regression` | oui | non | oui | oui |
| `ridge` | non | oui | — | oui |
| `svm` | oui | oui | oui | oui |

## Gradient boosting rapide (`hist_gradient_boosting`)
`HistGradientBoostingClassifier` / `HistGradientBoostingRegressor` : les nombres sont regroupés en 255
tranches au plus, ce qui rend l'entraînement bien plus rapide sur un gros fichier. Sur 100 000 lignes et
9 colonnes : environ 1,3 s d'entraînement contre 27 s pour `gradient_boosting` et 19 s pour la forêt
aléatoire, pour une exactitude équivalente. Sur quelques centaines de lignes, il n'apporte rien de plus.
Il gère lui-même les **valeurs manquantes** : les nombres et dates lui arrivent sans remplacement ni mise à
l'échelle, un vide reste donc une information. Au-delà de 10 000 lignes, il réserve 10 % du jeu
d'entraînement pour s'arrêter quand il ne progresse plus (le jeu de test n'y participe pas).
Paramètres : `max_iter` (nombre d'arbres), `learning_rate`, `max_leaf_nodes`, `max_depth`, `l2_regularization`.

## Texte libre en mots-clés (`text_columns`)
Une colonne de texte libre (commentaire, description : la moitié au moins des valeurs comptent plusieurs mots,
presque toutes différentes) est écartée d'office, comme un identifiant. Cochée, elle passe par
`TfidfVectorizer` : minuscules, accents retirés, mots de 2 lettres ou plus, 500 mots les plus fréquents au plus
(appris sur la partie entraînement seulement), poids TF-IDF atténué (`sublinear_tf`). Une case vide donne
« aucun mot » ; un mot jamais vu est ignoré. Avec le gradient boosting rapide, le tableau devient dense : sur un
gros fichier, cela coûte de la mémoire. L'importance par permutation traite la colonne de texte comme un tout.

## Catégories très rares (signal avant l'entraînement)
Seuils : une catégorie d'une colonne explicative est rare sous 5 lignes, une classe de la colonne à prédire sous
10. Les valeurs sont comparées sans les espaces autour (« Nice » et « Nice  » comptent ensemble). Rien n'est
regroupé ni retiré : à l'entraînement, une catégorie absente de la partie entraînement est ignorée par
l'encodage (`handle_unknown="ignore"`), comme une catégorie inconnue à la prédiction.

## Régression logistique et paramètre C
`C` est la force de régularisation inverse : plus il est petit, plus le modèle est simple. Depuis
scikit-learn 1.10, le modèle attend `alpha = 1/C` (`C` disparaît en 1.14) : ML Hub garde `C` dans le
formulaire, la recherche et la fiche, et passe `alpha` au modèle. Les résultats sont identiques.

## SVM et probabilités
En classification, le SVM est enveloppé dans `CalibratedClassifierCV(SVC(), method="sigmoid", ensemble=False)` :
les probabilités viennent d'un calibrage par validation croisée sur le jeu d'entraînement (5 découpes, moins
si une classe est rare). Avec moins de 2 exemples d'une classe, le SVM fonctionne sans probabilités (pas d'AUC).

## Pondération des classes
À cocher quand une classe est rare : les erreurs sur la classe rare coûtent plus cher à l'entraînement.
Elle améliore en général le **rappel** de la classe rare, au prix d'une **précision** plus faible et d'une
accuracy globale parfois moindre. Juge le résultat avec l'accuracy équilibrée et le tableau « par classe ».

## Choix automatique de l'algorithme (`algorithm: "auto"`)
Chaque algorithme candidat, avec ses réglages par défaut, est évalué par validation croisée **sur la partie
entraînement seulement** (`cross_val_score`, mêmes découpes que la recherche : stratifiées en classification,
chronologiques si le découpage l'est). Le meilleur score moyen l'emporte, puis le modèle est entraîné et mesuré
sur le jeu de test comme d'habitude. Critère par défaut : `f1_weighted` (`balanced_accuracy` si les classes sont
pondérées), `r2` en régression. Dans la liste par défaut, le SVM est écarté au-delà de 10 000 lignes
d'entraînement (trop lent) et, avec la pondération, les algorithmes qui ne la gèrent pas (`knn`). Un écart de
score plus petit que l'écart-type ne départage pas vraiment deux algorithmes : le tableau de la fiche le montre.

## Ensembles (`ensemble`)
Un ensemble combine de 2 à 8 modèles. Chaque membre est un Pipeline complet (le prétraitement propre à son
algorithme, puis le modèle) avec ses paramètres ; le tout est un `VotingClassifier` (vote souple : moyenne des
probabilités de chaque classe ; vote majoritaire si un membre n'en donne pas) ou un `VotingRegressor`
(moyenne des prédictions). Il est entraîné sur la partie entraînement et mesuré sur le jeu de test, comme un
modèle ordinaire : prédiction, explication, graphiques, export, réentraînement et validation croisée
fonctionnent de la même façon. Les membres pris dans des versions existantes doivent venir du même dataset,
de la même cible et du même découpage que la version de référence : l'ensemble voit alors exactement les
mêmes lignes d'entraînement et de test. Les scores de chaque membre sur le test sont affichés pour
information ; ils ne servent à rien choisir. Pas de recherche d'hyperparamètres sur un ensemble (chaque membre
garde ses paramètres) ; pondération des classes possible seulement avec des membres qui la gèrent par
`class_weight` (pas `gradient_boosting`). Un ensemble ne contient pas d'autre ensemble.

## Recherche automatique d'hyperparamètres
`RandomizedSearchCV` : tire `n_iter` combinaisons dans l'espace de `registry.SEARCH_SPACES`, les évalue
par validation croisée **sur le jeu d'entraînement seulement**, garde la meilleure et la réentraîne.
Le score du jeu de test reste donc une estimation honnête. Le coût est de `n_iter × cv` entraînements.

### Optimisation avec Optuna (`search.method: "optuna"`)
Bouton « Optimiser les paramètres » de la page Entraîner. [Optuna](https://optuna.org) explore les intervalles
de `registry.OPTUNA_SPACES` (entiers et réels, souvent en échelle logarithmique, « aucune limite » possible pour
une profondeur) avec l'échantillonneur TPE : chaque essai est choisi d'après les résultats des précédents, ce
qui trouve en général de meilleurs réglages qu'un tirage au hasard pour le même nombre d'essais (10 à 200,
50 par défaut dans l'interface). Graine fixe : la même demande donne les mêmes essais.

- Chaque essai est évalué par validation croisée **sur le jeu d'entraînement seulement**, avec les mêmes
  découpes que la recherche aléatoire (stratifiées en classification, `TimeSeriesSplit` en chronologique) et le
  même critère (`r2` par défaut en régression).
- Les paramètres du formulaire (valeurs par défaut le plus souvent) sont évalués d'abord : c'est le **score de
  départ**. Le **gain** est l'écart entre le meilleur essai et ce score ; si aucun essai ne fait mieux, les
  paramètres de départ sont gardés (gain 0).
- Un essai qui échoue (combinaison impossible) est noté en échec, la recherche continue.
- Le modèle final est entraîné sur tout le jeu d'entraînement avec les paramètres retenus. Coût :
  `(n_iter + 1) × cv` entraînements, plus l'entraînement final.
- Pendant le calcul, l'avancement (essai en cours, meilleur score, meilleurs paramètres) est visible dans le
  job ; l'annulation arrête la recherche immédiatement, comme pour la recherche aléatoire.

## Seuil de décision (deux classes)
Un classifieur donne une probabilité ; par défaut, il répond la classe surveillée au-delà de 50 %. Baisser
le seuil fait rater moins de cas (rappel plus haut) au prix de plus de fausses alertes (précision plus basse) ;
le monter fait l'inverse.
Le seuil se choisit sur des prédictions **hors découpe du jeu d'entraînement** : validation croisée en 5
découpes (moins si une classe est rare ; `TimeSeriesSplit` avec un découpage chronologique), chaque ligne
étant prédite par un modèle qui ne l'a pas vue. Les seuils de 0,01 à 0,99 (pas de 0,01) sont essayés :
- `f1` : le meilleur F1 de la classe surveillée ;
- `recall` : le seuil le plus haut dont le rappel atteint le minimum demandé (donc le moins de fausses alertes) ;
- `cost` : le plus petit total « fausses alertes + coût × cas ratés » ;
- `manual` : la valeur donnée.
À égalité, le seuil le plus proche de 0,5. Le modèle déjà entraîné n'est pas réentraîné : il est enveloppé dans
`FixedThresholdClassifier(FrozenEstimator(pipeline))`, qui garde le seuil même exporté hors de ML Hub.
Les métriques du jeu de test sont calculées avec ce seuil. L'AUC, elle, ne dépend pas du seuil.

## Explication d'une prédiction
La part de chaque colonne est sa **valeur de Shapley par rapport à un cas type** : la variation moyenne de la
prédiction quand on remplace la valeur type de la colonne par celle de la ligne, en moyenne sur tous les ordres
possibles de remplacement. Le cas type vient de la fiche (médiane, valeur la plus fréquente, milieu de la
période d'une date). Les parts s'additionnent exactement à la différence entre la ligne et le cas type.
Jusqu'à 12 colonnes, toutes les combinaisons sont évaluées (au plus 4 096 lignes) ; au-delà, 400 ordres tirés
au hasard (graine fixe, résultat reproductible). En classification, on explique une probabilité ; en
régression, la valeur prédite. C'est ce que fait le modèle, pas une relation de cause à effet.

## Dérive des données
La fiche garde la répartition de chaque colonne à l'entraînement : déciles et part de vides pour un nombre,
part des 30 valeurs les plus fréquentes (plus « autres » et vides) pour une catégorie. Un CSV à prédire
(30 lignes au moins) est comparé tranche par tranche avec l'**indice de stabilité (PSI)** :
Σ (part nouvelle − part d'origine) × ln(part nouvelle / part d'origine). Moins de 0,1 : stable ; de 0,1 à
0,25 : dérive modérée ; au-delà : forte. Une date est jugée sur la part de lignes hors de la période apprise
(mêmes paliers : 10 % et 25 %). Sans référence (modèle antérieur), on regarde la part de nombres hors de la
plage apprise et de catégories jamais vues. Une dérive ne veut pas dire que les prédictions sont fausses,
mais que le score mesuré au test ne vaut peut-être plus pour ces lignes.

**Alertes** : la même comparaison est faite sur chaque lot prédit d'au moins 30 lignes, et sur les 500 dernières
lignes prédites une à une (toutes les 200 lignes). Une colonne en dérive forte (ou modérée, selon
`MLHUB_DRIFT_ALERT`) crée une alerte, montrée dans la fiche et notée dans le journal d'activité.

## Repérage des fuites de données
Une fuite, c'est une colonne qui contient la réponse mais ne sera pas connue au moment de prédire (une date
de résiliation pour prédire le churn, un montant final pour prédire un prix). Le modèle paraît excellent au
test puis échoue en vrai.
Pour chaque colonne, un petit arbre de décision (`min_samples_leaf` ≥ 5) n'utilisant **que cette colonne**
est évalué par validation croisée en 3 découpes, **sur la partie entraînement seulement** (au plus 5 000
lignes). Les vides sont gardés comme une information : une colonne remplie seulement pour une classe est
une fuite classique. Les dates sont comparées comme des instants, les textes par catégorie.
Score : exactitude équilibrée (classification) ou R² (régression). Au-delà de **0,95**, la colonne est
signalée. Sur les données d'exemple, la meilleure colonne seule plafonne à 0,69 (churn) et 0,45 (prix).
Limites : une fuite répartie sur plusieurs colonnes (par exemple prix au m² et surface) n'est pas vue, et
une colonne très prédictive peut être tout à fait légitime. Le contrôle signale, il n'exclut rien.

## Ajouter un algorithme
1. Ajoute une entrée dans `ALGORITHMS` (`backend/registry.py`) : libellé, classes sklearn par tâche, paramètres.
2. Optionnel : ajoute-le à `SEARCH_SPACES` (recherche aléatoire), `OPTUNA_SPACES` (Optuna, les deux vont
   ensemble : un test le vérifie, avec des bornes dans celles du formulaire) et `BALANCE` (pondération des classes).
3. Ajoute une ligne au tableau ci-dessus (un test échoue sinon).
4. Le formulaire du front se génère tout seul.
