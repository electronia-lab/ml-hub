# Guide d'utilisation

> Le parcours pas à pas est dans [guide-utilisateur.md](guide-utilisateur.md) et l'administration (comptes, webhooks, import de modèles) dans [guide-admin.md](guide-admin.md). Cette page garde les précisions et les cas particuliers.

## Démarrer
Voir le [README](../README.md) pour lancer le backend (port 8000) et le front (port 5173).

## Tableau de bord
La page **Tableau de bord** (tous les rôles) résume tous les modèles : nombre de modèles et de versions,
modèles avec une dérive à voir, réentraînements planifiés et date du prochain. Le tableau montre une ligne
par modèle, avec sa version par défaut (sinon la plus récente) : score principal et écart avec la version
précédente, petite courbe des scores de toutes les versions, date du dernier entraînement, alertes de dérive
non vues (colonnes en cause) et prochain réentraînement (« dernier passage en échec » le cas échéant). Les
modèles avec une dérive ou un échec apparaissent en premier ; un clic sur le nom ouvre la fiche.

## 1. Entraîner
1. Importe un CSV ou un fichier Excel (.xlsx), ou choisis un dataset existant. Si le classeur a plusieurs
   feuilles, ML Hub te demande laquelle lire. La première ligne de la feuille doit contenir les noms des
   colonnes ; les lignes et colonnes vides sont ignorées. Un ancien fichier .xls doit d'abord être enregistré
   en .xlsx depuis Excel. Une formule donne la valeur qu'Excel a enregistrée : un classeur produit par un
   programme et jamais ouvert dans Excel peut avoir ces cases vides.
2. Choisis la **colonne à prédire** ; le type de problème est proposé automatiquement.
3. Dans « Colonnes utilisées », décoche ce qui ne doit pas influencer le modèle : un identifiant, une colonne
   qui n'existera pas au moment de la prédiction, ou une colonne qui **révèle la réponse**.
   ML Hub t'aide pour cette dernière : une colonne qui, **à elle seule**, prédit presque parfaitement la
   réponse est marquée « fuite probable ». Demande-toi si elle sera connue au moment de prédire : si non,
   décoche-la. Le contrôle n'exclut rien de lui-même, et il ne voit pas une fuite répartie sur plusieurs
   colonnes. Les colonnes suspectes laissées dans le modèle sont rappelées dans sa fiche.
   Une colonne de dates (`2024-03-15`, `15/03/2024`, avec ou sans heure) est utilisée comme **année, mois
   et jour de la semaine** : utile pour des ventes plus fortes le week-end ou en décembre. Pour `03/04/2024`,
   l'ordre jour/mois est déduit des autres valeurs (jour d'abord par défaut).
   Une colonne de **texte libre** (commentaires, avis, descriptions) est décochée au départ. Coche-la pour que
   ses mots servent au modèle : « résilier », « panne », « satisfait »… Seuls les mots comptent, pas leur
   ordre : « pas satisfait » contient « satisfait ». Vérifie qu'elle ne révèle pas la réponse (un commentaire
   écrit après coup, par exemple), le repérage des fuites ne la teste pas.
   ML Hub signale aussi les **catégories très rares** (moins de 5 lignes, comme une ville citée deux fois) et
   les classes à prédire de moins de 10 lignes. Le modèle ne peut presque rien en apprendre : elles risquent de
   tomber toutes dans le test (jamais vues) ou de donner une règle tirée de 2 ou 3 exemples. Regroupe-les dans ta
   source (en « autre » par exemple), ajoute des lignes ou décoche la colonne. Ce n'est qu'un signal.
4. Choisis l'algorithme et ses paramètres, ou active la **recherche automatique**. Si tu ne sais pas lequel
   prendre, choisis **Automatique : essayer plusieurs algorithmes** : ML Hub les compare sur les données
   d'entraînement et garde le meilleur ; la fiche du modèle montre le classement. Pour un gros fichier
   (plusieurs dizaines de milliers de lignes), préfère le **gradient boosting rapide** : il est bien plus
   rapide et gère seul les cases vides.
5. Si une classe est rare, coche **Pondérer les classes**.
   Si les données évoluent dans le temps (ventes, prix, fréquentation…), coche **Découpage chronologique** et
   choisis la colonne de temps : le modèle apprend sur le passé et il est testé sur la période la plus récente,
   ce qui donne un score réaliste. Avec un découpage aléatoire, il « verrait le futur » et paraîtrait meilleur
   qu'il ne l'est. Attention : une année utilisée comme variable ne sait pas extrapoler aux années jamais vues.
6. Donne un nom au modèle et lance (« Entraîner »), ou clique **Optimiser les paramètres** : Optuna cherche
   d'abord les meilleurs réglages (50 essais par défaut, chacun guidé par les précédents), puis le modèle est
   entraîné avec eux ; l'encadré de progression montre l'essai en cours et le meilleur score trouvé. Tu peux changer de page : l'entraînement continue sur le serveur.
   « Derniers entraînements », sous le bouton, garde la trace des 5 derniers, même après un redémarrage du
   serveur. Un entraînement coupé par un redémarrage y apparaît comme interrompu : le bouton « Relancer »
   le relance avec les mêmes réglages (il repart de zéro).
   **Annuler** : pendant l'entraînement, le bouton « Annuler » l'arrête. Rien n'est enregistré. L'arrêt est immédiat, même
   en pleine recherche automatique. Un entraînement annulé peut aussi être relancé. La validation croisée de la page Comparer
   s'annule de la même façon.

## 2. Lire les résultats
- Compare l'accuracy au repère « classe la plus fréquente » : un modèle utile doit faire nettement mieux.
- Si une classe est rare, regarde le **rappel de cette classe** dans le tableau « par classe », pas seulement l'accuracy.
- Avec la recherche automatique, le score de validation croisée sert à choisir les paramètres ; le score du
  jeu de test est l'estimation finale. Après une optimisation Optuna, la fiche donne le nombre d'essais et le
  gain obtenu (R² en régression) par rapport aux paramètres de départ.
- **Seuil de décision** (cible à deux classes, page Entraîner) : par défaut, le modèle répond « oui » quand il
  en est sûr à plus de 50 %. Tu peux choisir la classe à surveiller et l'objectif : le meilleur équilibre,
  ne rater presque aucun cas (rappel minimum), tenir compte du coût d'un cas raté face à une fausse alerte,
  ou fixer le seuil toi-même. Le seuil est choisi sur l'entraînement ; la fiche montre la courbe
  précision / rappel et ce que le seuil change par rapport à 50 %. La page Prédire rappelle le seuil.

- **Graphiques** (sous les mesures, et dans le rapport imprimable) :
  - la **matrice de confusion** est colorée selon la part de chaque vraie classe : une diagonale foncée et le
    reste clair, c'est un modèle qui classe bien ; une case foncée hors diagonale montre la confusion la plus
    fréquente ;
  - la **courbe ROC** monte d'autant plus vite vers le coin en haut à gauche que le modèle sépare bien les
    classes (la diagonale = le hasard) ; la **courbe précision / rappel** montre combien d'alertes restent
    justes quand on cherche à repérer plus de cas ;
  - en régression, **prédit contre réel** (les points doivent suivre la diagonale) et la **répartition des
    erreurs** (centrée sur 0 : pas de biais ; une longue traîne d'un côté : le modèle se trompe surtout dans
    ce sens).
  Passe la souris sur un graphique pour lire les valeurs. Le bouton **Télécharger (PNG)** sous chaque
  graphique (et sous la matrice de confusion) enregistre une image avec le titre, le modèle, la version et
  la légende, prête pour un document ou une présentation. Un modèle entraîné avant cette version n'a que la
  matrice et les barres : réentraîne-le pour obtenir les courbes.
- La section **Importance des variables** montre sur quelles colonnes le modèle s'appuie : la barre mesure la
  baisse du score quand on mélange la colonne. Une colonne très importante et suspecte (un identifiant, une
  information connue seulement après coup) signale souvent une fuite de données : exclue-la et réentraîne.

### Rapport imprimable
Dans la fiche d'un modèle, **Rapport** ouvre une page à imprimer ou à enregistrer en PDF (bouton en haut de la
page) : résultats, importance des variables, seuil, réglages, colonnes attendues et limites du modèle en clair.
Pratique pour présenter un modèle à quelqu'un qui n'utilise pas ML Hub.

### Réentraîner sur de nouvelles données
Dans la fiche d'un modèle, **Réentraîner…** crée la version suivante sur un autre dataset, avec exactement les
mêmes réglages (colonnes, algorithme, paramètres, pondération, découpage, objectif de seuil). Importe d'abord le
nouveau CSV depuis « Entraîner ». Compare ensuite les deux versions dans « Comparer », puis promeus la meilleure.

### Combiner plusieurs modèles (ensemble)
Dans la fiche d'un modèle, **Créer un ensemble…** combine cette version avec d'autres : des versions déjà
entraînées sur les mêmes données (même dataset, même cible, même découpage) et / ou d'autres algorithmes avec
leurs réglages par défaut. Après un choix automatique, les mieux classés sont déjà cochés. En classification,
l'ensemble moyenne les probabilités de ses membres ; en régression, leurs prédictions. Il devient un modèle
comme les autres (prédiction, graphiques, rapport, export), mesuré sur le même jeu de test : sa fiche montre le
score de chaque membre pour juger ce que la combinaison apporte. Un ensemble n'est pas toujours meilleur que
son meilleur membre : compare-les dans « Comparer » (validation croisée) avant de le promouvoir.

### Comparer deux versions côte à côte
Dans la fiche, **Comparer avec…** ouvre la comparaison avec une autre version qui prédit la même chose (par
défaut, la version précédente du même modèle) ; le lien **comparer** de l'historique des versions fait de même
avec la version de la ligne. Tu vois les mesures des deux versions et l'écart (▲ : la version choisie fait
mieux, ▼ : moins bien), le F1 de chaque classe, les courbes ROC et précision / rappel superposées (choisis la
classe) et les deux matrices de confusion, ou en régression les deux graphiques prédit / réel. Si les deux
versions n'ont pas le même jeu de test, l'écart n'est qu'indicatif : la page **Comparer** les départage par
validation croisée sur les mêmes données.

### Tester une nouvelle version en conditions réelles (test A/B)
Dans la fiche, **Test A/B** → **Lancer un test A/B…** : choisis la version candidate et la part des appels
qu'elle reçoit (10 % par exemple). Les programmes qui appellent l'API simple sans numéro de version sont alors
répartis entre la version par défaut et la candidate (la page « Prédire » n'est pas concernée). Le tableau
compare les deux : nombre d'appels, temps de calcul, répartition des réponses et, si le programme renvoie les
vraies valeurs une fois connues, l'exactitude (ou l'erreur moyenne) de chacune. **Promouvoir … et arrêter**
fait de la candidate la version par défaut ; **Arrêter sans changer** garde l'actuelle.

### Données exactes de chaque version
Chaque entraînement garde une copie figée du fichier qui l'a nourri : la fiche affiche son empreinte et,
pour les data analysts et administrateurs, **Télécharger** et **Réimporter comme dataset**. Ainsi, même si le
dataset a été supprimé ou remplacé depuis, on peut retrouver les données d'une version et la réentraîner à
l'identique. Sur disque, ces copies ne prennent pas de place en plus tant que le dataset d'origine existe ;
elles sont effacées quand plus aucune version ne les utilise.

### Commentaires de l'équipe
Dans la fiche, **Commentaires de l'équipe** garde les remarques sur la version ouverte (« bon sur les grandes
entreprises, à surveiller sur les PME »), avec l'auteur et la date ; ceux des autres versions du modèle sont
à un clic. Tout le monde peut commenter ; l'auteur et les administrateurs peuvent supprimer.

### Réentraîner automatiquement (planification)
Dans la fiche, **Réentraînement planifié** → **Planifier un réentraînement…** : choisis les données, la fréquence
(chaque jour, chaque semaine, tous les 30 jours ou un autre nombre de jours) et l'heure (celle de ton
navigateur). Coche « Prendre à chaque fois le plus récent import » pour suivre un fichier qui se met à jour :
importe simplement la nouvelle version du même fichier depuis « Entraîner » (elle devient « ventes-2 »,
« ventes-3 »…), le passage suivant la prendra ; s'il n'y a rien de neuf, le passage est sauté. Chaque passage
réentraîne la version promue (sinon la plus récente) avec ses réglages et crée la version suivante. Le tableau
montre le prochain passage et le résultat du dernier ; **Lancer maintenant**, **Suspendre** et **Supprimer**
sont à côté. Le serveur doit tourner à l'heure prévue : un passage manqué n'est pas rattrapé.

### Historique des versions
Dès qu'un modèle a deux versions, sa fiche montre leur **historique** : une courbe du score principal
(accuracy ou R²) de la plus ancienne à la plus récente, et un tableau avec la date, l'algorithme, le dataset
et toutes les mesures. La meilleure version est marquée. Attention : chaque version est notée sur son propre
jeu de test. Si les versions viennent de datasets différents, ML Hub le signale, car un écart de score peut
alors venir des données plutôt que du modèle ; « Comparer » tranche sur un même dataset. Une version supprimée
disparaît de l'historique.

## 3. Comparer
L'onglet **Comparer** met côte à côte les modèles qui prédisent la même cible : tableau triable avec la
meilleure valeur marquée ★, et un diagramme par indicateur. Prévois le même dataset et la même part de test
pour une comparaison équitable (un avertissement s'affiche sinon).

### Validation croisée
Sous le tableau, **Validation croisée** réentraîne les modèles cochés sur les mêmes découpes d'un même dataset
(chaque ligne sert une fois au test) et affiche moyenne ± écart-type. C'est plus fiable qu'un seul découpage :
sur `clients_churn.csv`, la même forêt aléatoire obtient entre 0,81 et 0,93 d'accuracy selon le découpage,
alors que la validation croisée donne environ 0,86 ± 0,02. Si les modèles viennent de datasets différents,
choisis celui qui contient toutes leurs colonnes. Les modèles réglés par recherche automatique sont un peu
avantagés (leurs paramètres ont été choisis sur une partie de ces données) : ils sont marqués d'une *.

## 4. Prédire
Choisis un modèle, saisis les valeurs ou importe un CSV ou un fichier Excel. Quand un modèle a plusieurs versions, celle que tu as
**promue** (bouton « Promouvoir » dans Modèles) est proposée en premier et marquée « par défaut » ; sans
promotion, c'est la plus récente. Les avertissements orange signalent une valeur
vide, hors plage ou une catégorie inconnue : la prédiction est alors moins fiable.

En saisie manuelle, la virgule décimale est acceptée (`85,5`) et un champ laissé vide est remplacé par la
valeur médiane (ou la plus fréquente) de l'entraînement, avec un avertissement.

Sous le résultat d'une saisie manuelle, **« Pourquoi cette réponse ? »** compare la ligne à un cas type
(médianes et valeurs les plus fréquentes) et montre ce que chaque colonne a changé : barre vers la droite si
elle pousse la probabilité (ou la valeur) vers le haut, vers la gauche sinon. Les écarts s'additionnent
exactement (ce sont des valeurs de Shapley, comme celles de la bibliothèque SHAP, calculées exactement
jusqu'à 12 colonnes). C'est la logique du modèle, pas forcément une cause réelle. Pour un **fichier**, le
bouton **Pourquoi ?** au début de chaque ligne de l'aperçu affiche la même explication pour cette ligne.

Avec un **fichier CSV** (30 lignes au moins), ML Hub vérifie aussi que les lignes ressemblent aux données
d'entraînement. Un encadré liste les colonnes qui ont changé (dérive modérée ou forte), par exemple
« médiane 75 contre 47 à l'entraînement » ou « 60 % des dates après la période apprise ». Dans ce cas, le
score mesuré au test ne vaut peut-être plus : vérifie les données ou réentraîne avec des données récentes.

ML Hub surveille aussi les prédictions faites par l'API ou par d'autres programmes : une dérive forte crée une
**alerte de dérive**. Le modèle porte alors un badge « dérive » dans la liste, et sa fiche affiche un encadré
avec la date, la version, le nombre de lignes et les colonnes en cause ; **Marquer comme vues** le retire.
Les alertes apparaissent aussi dans la page **Activité**.

## 5. Partager un modèle
Dans la fiche, **Exporter (.zip)** télécharge le modèle et sa fiche. Sur l'autre poste, « Importer un modèle »
(page Modèles) l'ajoute comme nouvelle version. **N'importe que des fichiers dont tu connais la source** : un
modèle contient du code exécuté à son chargement (format pickle), un fichier piégé pourrait agir sur ton ordinateur.
L'import est refusé si l'archive contient autre chose que les deux fichiers attendus ou si la fiche est incohérente.
Le modèle importé doit venir d'une version de scikit-learn compatible.

Un **modèle entraîné ailleurs** (fichier `.joblib` ou `.pkl` d'un Pipeline scikit-learn) s'importe aussi :
« Importer un modèle… » → « Modèle scikit-learn entraîné ailleurs », puis choisis un dataset qui contient la
colonne à prédire. ML Hub en tire la liste des colonnes attendues et calcule les scores sur ses lignes
(trop optimistes si ces lignes ont servi à l'entraîner). Le modèle se prédit, s'explique et se compare comme
les autres, mais ne peut pas être réentraîné. Mêmes précautions : seulement des fichiers de confiance.

### Utiliser un modèle depuis un autre programme
Dans la fiche, **Utiliser depuis un programme** donne une commande prête à copier. Elle appelle
`/api/v1/predict/<nom>`, qui prend toujours la version promue (sinon la plus récente) : quand tu promeus une
meilleure version, les programmes qui l'appellent en profitent sans rien changer. Le détail est dans
`docs/api.md`, section « API simple ». En Python, le paquet `mlhub-client` (dossier `clients/python`, voir son
README) fait les mêmes appels en une ligne : `Client(url, api_key=…).predict("nom", row={…})`.

## Comptes, rôles et clés d'API
Si le serveur a été lancé avec `MLHUB_AUTH=1`, l'interface demande d'abord de se connecter avec ton nom et ton
mot de passe (ou une clé d'API, pour un compte qui n'a pas de mot de passe). Ce que tu vois dépend de ton rôle :

| Rôle | Peut |
|---|---|
| lecteur | consulter les modèles (fiche, historique, rapport) et prédire |
| data analyst | en plus : importer des données, entraîner, comparer, promouvoir, renommer, exporter, supprimer |
| administrateur | tout, dont la page **Utilisateurs** et l'import de modèles (.zip) |

Ton nom apparaît en bas du menu : la page de ton compte permet de changer ton mot de passe, de créer des clés
d'API (une par programme, par exemple) et de révoquer celles qui ne servent plus. Une clé ne s'affiche qu'à sa
création : copie-la tout de suite. Une connexion dure 12 heures ; **Se déconnecter** l'efface de ce navigateur.
Chaque clé est limitée à 1000 requêtes par minute (réglable par `MLHUB_RATE_LIMIT`) : au-delà, le programme
reçoit une erreur 429 qui dit combien de secondes attendre. La colonne « Dernière minute » montre l'usage
de chaque clé.

Dans **Utilisateurs**, un administrateur crée les comptes, change leur rôle, les désactive, remet un mot de
passe à zéro et gère leurs clés. Le dernier administrateur actif ne peut être ni rétrogradé, ni désactivé, ni
supprimé. Mot de passe oublié par le seul administrateur : `python manage.py set-password <nom>` sur le
serveur.

### Activité
La page **Activité** (administrateurs ; tout le monde quand l'authentification est éteinte) liste qui a fait
quoi et quand : entraînements, modèles enregistrés, prédictions (avec le nombre de lignes), suppressions,
exports et imports, comptes et clés, connexions, et accès refusés (en rouge). Filtre par utilisateur, par
action, ou sur les seuls refus pour repérer une tentative d'accès. Les consultations simples ne sont pas
notées ; le journal garde un an d'historique.

### Webhooks
La page **Webhooks** (administrateurs ; tout le monde quand l'authentification est éteinte) fait appeler une
adresse à la fin de chaque entraînement (réussi, ou en échec et annulé) et à chaque alerte de dérive : donne un
nom, l'adresse et coche les événements. **Tester** envoie tout de suite un essai et affiche la réponse ; le
tableau montre le résultat du dernier envoi. Chaque envoi est signé avec le secret du webhook (**Voir le
secret**, **Nouveau secret**) : le destinataire peut recalculer le HMAC-SHA256 du corps et le comparer à
l'en-tête `X-MLHub-Signature`. Un envoi en échec est retenté une fois puis noté dans **Activité**.

## 6. Ranger
Tout le ménage se fait depuis l'interface :
- **Un modèle** : dans sa fiche, « Supprimer » retire la version affichée ; « Supprimer toutes les versions »
  retire le modèle entier.
- **Les datasets** : en bas de la page Modèles, chaque dataset indique combien de modèles en viennent ;
  le supprimer ne touche pas à ces modèles (mais la validation croisée ne pourra plus l'utiliser).
- **L'historique des entraînements** : « Effacer l'historique », sous « Derniers entraînements » (page Entraîner).

Renommer s'applique à toutes les versions d'un modèle. Supprimer est définitif, et un numéro de version
supprimé n'est jamais redonné : après avoir supprimé `v2`, le prochain entraînement sera `v3`. Un nom dont
toutes les versions ont été supprimées ne peut pas être repris par un renommage (il peut l'être par un entraînement,
qui continue sa numérotation). Les noms sont simplifiés :
minuscules, accents retirés, espaces remplacés par des tirets (« Modèle été » devient `modele-ete`).
