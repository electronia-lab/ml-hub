# Guide utilisateur

Ce guide accompagne pas à pas l'utilisation de ML Hub depuis l'interface web : importer des données,
entraîner un modèle, lire ses résultats, le faire évoluer et s'en servir pour prédire. Pour installer ou
démarrer l'application, voir le [README](../README.md) ; pour les comptes, webhooks et réglages du serveur,
voir le [guide d'administration](guide-admin.md).

Adresse de l'interface : http://127.0.0.1:8080 en conteneurs, http://localhost:5173 en développement.

## 1. Se connecter

Si l'administrateur a activé la connexion, l'interface demande d'abord ton nom et ton mot de passe (ou une
clé d'API, pour un compte qui n'a pas de mot de passe). Une connexion dure 12 heures ; **Se déconnecter**
l'efface de ce navigateur. Sans connexion activée, tu arrives directement sur la page **Modèles**.

Ce que tu vois dépend de ton rôle :

| Rôle | Peut |
|---|---|
| lecteur | consulter les modèles (fiche, historique, rapport), le tableau de bord, prédire, commenter |
| data analyst | en plus : importer des données, entraîner, comparer, planifier, promouvoir, renommer, exporter, supprimer |
| administrateur | tout, dont les pages Utilisateurs, Activité, Webhooks et l'import de modèles |

Les menus et boutons que ton rôle ne permet pas sont masqués.

## 2. Se repérer dans l'interface

| Page | Pour |
|---|---|
| **Tableau de bord** | l'état de tous les modèles d'un coup d'œil |
| **Modèles** | la liste des modèles et leurs fiches ; les datasets importés (en bas de page) |
| **Comparer** | mettre côte à côte les modèles qui prédisent la même chose |
| **Entraîner** | importer des données et créer un modèle |
| **Prédire** | utiliser un modèle sur une saisie ou un fichier |
| **Mon compte** (ton nom, en bas du menu) | mot de passe et clés d'API |

## 3. Importer des données

Dans **Entraîner**, importe un fichier **CSV** ou **Excel** (`.xlsx`), ou choisis un dataset déjà importé.

- **CSV** : les fichiers produits par Excel sous Windows sont acceptés tels quels (encodage Windows, séparateur
  `;`, virgule décimale `85,5`).
- **Excel** : si le classeur a plusieurs feuilles, ML Hub te demande laquelle lire. La première ligne doit
  contenir les noms de colonnes ; les lignes et colonnes vides sont ignorées. Une formule donne la valeur
  qu'Excel a enregistrée : un classeur produit par un programme et jamais ouvert dans Excel peut avoir ces
  cases vides. Un ancien fichier `.xls` doit d'abord être enregistré en `.xlsx` depuis Excel.
- Un même fichier importé plusieurs fois devient `ventes`, `ventes-2`, `ventes-3`… : utile pour suivre un
  fichier qui se met à jour (voir [Réentraîner automatiquement](#réentraîner-automatiquement)).

## 4. Entraîner un modèle

1. **Colonne à prédire** : choisis-la ; le type de problème est proposé automatiquement
   (classification pour des catégories comme « oui / non », régression pour un nombre comme un prix).
2. **Colonnes utilisées** : décoche ce qui ne doit pas influencer le modèle : un identifiant, une colonne qui
   n'existera pas au moment de prédire, ou une colonne qui **révèle la réponse**. ML Hub t'aide :
   - **Fuite probable** : une colonne qui, à elle seule, prédit presque parfaitement la réponse est signalée.
     Demande-toi si elle sera connue au moment de prédire ; si non, décoche-la. Le contrôle n'exclut rien de
     lui-même et ne voit pas une fuite répartie sur plusieurs colonnes.
   - **Dates** (`2024-03-15`, `15/03/2024`, avec ou sans heure) : utilisées comme année, mois et jour de la
     semaine. Pour `03/04/2024`, l'ordre jour / mois est déduit des autres valeurs (jour d'abord par défaut).
   - **Texte libre** (commentaires, avis) : décoché au départ. Coche-le pour que ses mots servent au modèle
     (« résilier », « panne »…). Seuls les mots comptent, pas leur ordre : « pas satisfait » contient
     « satisfait ». Vérifie qu'il ne révèle pas la réponse.
   - **Catégories très rares** (moins de 5 lignes) et classes de moins de 10 lignes : signalées, car le modèle
     ne peut presque rien en apprendre. Regroupe-les dans ta source (« autre »), ajoute des lignes ou décoche
     la colonne. Ce n'est qu'un signal.
3. **Algorithme** : choisis-le avec ses paramètres, active la **recherche automatique** des paramètres, ou
   prends **Automatique : essayer plusieurs algorithmes** : ML Hub les compare sur les données
   d'entraînement et garde le meilleur (la fiche montre le classement). Pour un gros fichier (plusieurs
   dizaines de milliers de lignes), préfère le **gradient boosting rapide**.
4. **Options** :
   - **Pondérer les classes** si une classe est rare ;
   - **Découpage chronologique** si les données évoluent dans le temps (ventes, prix…) : le modèle apprend sur
     le passé et il est testé sur la période la plus récente, ce qui donne un score réaliste ;
   - **Seuil de décision** (cible à deux classes) : choisis la classe à surveiller et l'objectif (meilleur
     équilibre, rappel minimum, coût d'un cas raté face à une fausse alerte, ou seuil fixé à la main). Le
     seuil est choisi sur l'entraînement, jamais sur le test.
5. **Nom du modèle** puis **lancer**. Le bouton **Optimiser les paramètres**, à côté d'« Entraîner », cherche
   d'abord les meilleurs réglages avec Optuna (50 essais par défaut, chacun choisi d'après les précédents ;
   réglable dans « Rechercher automatiquement les meilleurs paramètres »), puis entraîne le modèle avec eux.
   Pendant la recherche, un encadré montre l'essai en cours, le score de départ, le meilleur score et les
   meilleurs paramètres. Compte quelques secondes à quelques minutes selon la taille des données. Chaque entraînement crée une **nouvelle version** (`v1`, `v2`…). Tu
   peux changer de page : l'entraînement continue sur le serveur.
6. **Suivre** : « Derniers entraînements », sous le bouton, garde les 5 derniers, même après un redémarrage.
   **Annuler** arrête immédiatement un entraînement (rien n'est enregistré). Un entraînement annulé ou
   interrompu par un redémarrage se **relance** avec les mêmes réglages.

## 5. Lire les résultats

Ouvre le modèle dans **Modèles** : sa fiche montre les mesures, les graphiques et les réglages.

- **Repère** : compare l'accuracy à « classe la plus fréquente ». Un modèle utile doit faire nettement mieux.
- **Classe rare** : regarde le **rappel de cette classe** dans le tableau « par classe », pas seulement
  l'accuracy.
- **Recherche automatique** : le score de validation croisée sert à choisir les paramètres ; le score du jeu
  de test est l'estimation finale. Après une optimisation Optuna, la fiche indique le **nombre d'essais** et le
  **gain** obtenu (en R² pour une régression) par rapport aux paramètres de départ.
- **Graphiques** (survol pour lire les valeurs, bouton **Télécharger (PNG)** sous chacun) :
  - **matrice de confusion** : une diagonale foncée et le reste clair, c'est un modèle qui classe bien ;
  - **courbe ROC** : plus elle monte vite vers le coin en haut à gauche, mieux le modèle sépare les classes ;
  - **précision / rappel** : combien d'alertes restent justes quand on cherche à repérer plus de cas ;
  - en régression, **prédit contre réel** (les points suivent la diagonale) et **répartition des erreurs**
    (centrée sur 0 : pas de biais).
- **Importance des variables** : sur quelles colonnes le modèle s'appuie. Une colonne très importante et
  suspecte (identifiant, information connue après coup) signale souvent une fuite : exclue-la et réentraîne.
- **Historique des versions** (dès deux versions) : courbe du score principal et tableau de toutes les
  mesures, meilleure version marquée. Si les versions viennent de datasets différents, ML Hub le signale :
  l'écart peut venir des données plutôt que du modèle.
- **Rapport** : page à imprimer ou à enregistrer en PDF, avec résultats, réglages, colonnes et limites du
  modèle en clair, pour quelqu'un qui n'utilise pas ML Hub.

Le sens de chaque mesure est détaillé dans [model-card.md](model-card.md).

## 6. Faire évoluer un modèle

Toutes ces actions se trouvent dans la fiche du modèle.

### Promouvoir une version
**Promouvoir** fait de la version affichée la version **par défaut** du modèle : celle que proposent la page
Prédire et l'API sans numéro de version. Sans promotion, c'est la plus récente.

### Comparer deux versions côte à côte
**Comparer avec…** (ou le lien **comparer** de l'historique) montre les mesures des deux versions et l'écart
(▲ mieux, ▼ moins bien), le F1 de chaque classe, les courbes superposées et les deux matrices de confusion.
Si les jeux de test diffèrent, l'écart n'est qu'indicatif : la page **Comparer** les départage par
validation croisée.

### Réentraîner sur de nouvelles données
**Réentraîner…** crée la version suivante sur un autre dataset, avec exactement les mêmes réglages. Importe
d'abord le nouveau fichier depuis « Entraîner », compare ensuite les deux versions, puis promeus la meilleure.

### Réentraîner automatiquement
**Réentraînement planifié** → **Planifier un réentraînement…** : choisis les données, la fréquence (chaque
jour, chaque semaine, tous les 30 jours ou un autre nombre de jours) et l'heure (celle de ton navigateur).
Coche « Prendre à chaque fois le plus récent import » pour suivre un fichier qui se met à jour : importe
simplement sa nouvelle version, le passage suivant la prendra ; s'il n'y a rien de neuf, le passage est
sauté. **Lancer maintenant**, **Suspendre** et **Supprimer** sont à côté. Le serveur doit tourner à l'heure
prévue : un passage manqué n'est pas rattrapé.

### Combiner plusieurs modèles (ensemble)
**Créer un ensemble…** combine cette version avec d'autres versions entraînées sur les mêmes données et / ou
d'autres algorithmes. En classification, l'ensemble moyenne les probabilités ; en régression, les
prédictions. Il devient une version comme les autres ; sa fiche montre le score de chaque membre. Un ensemble
n'est pas toujours meilleur que son meilleur membre : compare avant de promouvoir.

### Tester une nouvelle version en conditions réelles (test A/B)
**Test A/B** → **Lancer un test A/B…** : choisis la version candidate et la part des appels qu'elle reçoit
(10 % par exemple). Les programmes qui appellent l'API sans numéro de version sont répartis entre la version
par défaut et la candidate (la page Prédire n'est pas concernée). Le tableau compare les deux : appels, temps
de calcul, réponses et, si le programme renvoie les vraies valeurs, la justesse de chacune.
**Promouvoir … et arrêter** fait de la candidate la version par défaut ; **Arrêter sans changer** garde
l'actuelle.

### Retrouver les données exactes d'une version
Chaque entraînement garde une copie figée du fichier qui l'a nourri : la fiche affiche son empreinte et
propose **Télécharger** et **Réimporter comme dataset**, même si le dataset a été supprimé depuis. Utile pour
réentraîner à l'identique.

### Commenter
**Commentaires de l'équipe** garde les remarques sur la version ouverte (« bon sur les grandes entreprises, à
surveiller sur les PME »), avec l'auteur et la date. Tout le monde peut commenter ; l'auteur et les
administrateurs peuvent supprimer.

## 7. Comparer des modèles

La page **Comparer** met côte à côte les modèles qui prédisent la même cible : tableau triable avec la
meilleure valeur marquée ★, et un diagramme par indicateur. Prévois le même dataset et la même part de test
pour une comparaison équitable (un avertissement s'affiche sinon).

**Validation croisée** : sous le tableau, elle réentraîne les modèles cochés sur les mêmes découpes d'un même
dataset (chaque ligne sert une fois au test) et affiche moyenne ± écart-type. C'est plus fiable qu'un seul
découpage. Les modèles réglés par recherche automatique sont un peu avantagés : ils sont marqués d'une *. La
validation croisée s'annule comme un entraînement.

## 8. Prédire

1. Dans **Prédire**, choisis un modèle. La version promue est proposée en premier (« par défaut »).
2. **Saisie manuelle** : remplis les champs. La virgule décimale est acceptée ; un champ vide est remplacé par
   la valeur médiane (ou la plus fréquente) de l'entraînement, avec un avertissement.
3. **Fichier** : importe un CSV ou un classeur Excel ; le résultat ajoute une colonne
   `prediction_<cible>` et se télécharge.

**Avertissements** (en orange) : valeur vide, hors de la plage vue à l'entraînement, ou catégorie inconnue.
La prédiction reste faite, mais elle est moins fiable.

**Pourquoi cette réponse ?** Sous le résultat d'une saisie (ou avec le bouton **Pourquoi ?** de chaque ligne
d'un fichier), ML Hub compare la ligne à un cas type et montre ce que chaque colonne a changé : barre vers la
droite si elle pousse la probabilité (ou la valeur) vers le haut, vers la gauche sinon. Ce sont des valeurs de
Shapley : elles s'additionnent exactement. C'est la logique du modèle, pas forcément une cause réelle.

**Dérive des données** : avec un fichier d'au moins 30 lignes, un encadré liste les colonnes qui ont changé
par rapport à l'entraînement (par exemple « médiane 75 contre 47 à l'entraînement »). Le score mesuré au test
ne vaut peut-être plus : vérifie les données ou réentraîne. ML Hub surveille aussi les prédictions faites par
l'API : une dérive forte crée une **alerte de dérive**, visible par un badge « dérive » dans la liste et un
encadré dans la fiche ; **Marquer comme vues** le retire.

## 9. Tableau de bord

La page **Tableau de bord** résume tous les modèles : nombre de modèles et de versions, modèles avec une
dérive à voir, réentraînements planifiés. Une ligne par modèle montre sa version par défaut, son score et
l'écart avec la version précédente, une petite courbe des scores, la date du dernier entraînement, les
alertes de dérive non vues et le prochain réentraînement. Les modèles qui demandent de l'attention (dérive,
échec d'un passage planifié) sont en tête ; un clic sur le nom ouvre la fiche.

## 10. Utiliser un modèle ailleurs

### Depuis un autre programme
Dans la fiche, **Utiliser depuis un programme** donne une commande prête à copier. Elle appelle
`/api/v1/predict/<nom>`, qui prend toujours la version par défaut : quand tu promeus une meilleure version,
les programmes en profitent sans rien changer. En Python, le
[client `mlhub-client`](../clients/python/README.md) fait le même appel en une ligne :

```python
from mlhub_client import Client
Client("http://127.0.0.1:8080", api_key="mlh_...").predict("churn", row={"age": 42, "ville": "Lyon"})
```

Toutes les routes sont décrites dans [api-reference.md](api-reference.md) et testables dans la documentation
interactive (`/api/v1/docs`).

### Clés d'API
Quand la connexion est activée, un programme s'identifie par une **clé d'API**. Crée-la dans **Mon compte**
(une par programme, par exemple) : elle ne s'affiche qu'à sa création, copie-la tout de suite. Révoque celles
qui ne servent plus. Chaque clé est limitée en nombre de requêtes par minute (1000 par défaut) : au-delà, le
programme reçoit une erreur `429` qui dit combien de secondes attendre. La colonne « Dernière minute » montre
l'usage de chaque clé.

### Partager un modèle avec un autre poste
**Exporter (.zip)** télécharge le modèle et sa fiche. Sur l'autre poste, un administrateur l'importe
(voir le [guide d'administration](guide-admin.md#8-importer-des-modèles)). N'échange que des fichiers de
confiance : un modèle contient du code exécuté à son chargement.

## 11. Ranger

- **Une version** : dans la fiche, **Supprimer** retire la version affichée ; **Supprimer toutes les
  versions** retire le modèle entier.
- **Renommer** s'applique à toutes les versions d'un modèle. Les noms sont simplifiés : minuscules, accents
  retirés, espaces remplacés par des tirets (« Modèle été » devient `modele-ete`).
- **Les datasets** : en bas de la page Modèles, chaque dataset indique combien de modèles en viennent ; le
  supprimer ne touche pas à ces modèles (la validation croisée ne pourra plus l'utiliser).
- **Fusionner par timestamp** (au-dessus de la liste des datasets) : réunit deux datasets enregistrés
  séparément, par exemple les flux IMU et articulations d'un robot. Choisis le dataset de référence (une ligne du
  résultat par ligne), le second dataset et la tolérance (5 ms par défaut) : chaque ligne reçoit la ligne du
  second dataset la plus proche dans le temps, si l'écart ne dépasse pas la tolérance. Les colonnes de temps
  sont devinées (`timestamp`, `ts`, `time`…) ou choisies ; une colonne présente des deux côtés prend `_x` et
  `_y`. Le nouveau dataset (par exemple `duck-imu-joints`) apparaît aussitôt dans **Entraîner**.
- **L'historique des entraînements** : **Effacer l'historique**, sous « Derniers entraînements ».

Supprimer est définitif, et un numéro de version supprimé n'est jamais redonné : après avoir supprimé `v2`,
le prochain entraînement sera `v3`.

## Pour aller plus loin

- [algorithms.md](algorithms.md) : les algorithmes, leurs paramètres et la recherche automatique.
- [model-card.md](model-card.md) : les champs de la fiche et la définition des mesures.
- [user-guide.md](user-guide.md) : précisions supplémentaires (exemples chiffrés, cas particuliers).
