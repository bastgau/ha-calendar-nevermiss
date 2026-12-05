# Plan exhaustif – Intégration HA « Calendar Notifier »

Dec 5, 2026 · @Bastien

## Objectif et périmètre

Une intégration personnalisée Home Assistant (custom_component) notifie une liste de destinataires des évènements d'une entité `calendar.*`, avec rappels multiples, retry, rattrapage après une panne et avis des notifications manquées.

**Convention de lecture.** Chaque affirmation est marquée : **\[Vérifié\]** = confirmé dans une source consultée ; **\[Déduit\]** = conception ou connaissance de HA non vérifiée dans cette session. Tout ce plan est une conception : aucun code n'a été écrit ni testé.

**Dans le périmètre**

- Un « notifieur » par configuration : un calendrier, des destinataires, des règles.
- Évènements ponctuels et évènements toute la journée.
- Plusieurs notifications par évènement (une liste de rappels, dont le début).
- Stock persistant, retry chaque minute, suivi par destinataire.
- Avis « n'a pas pu vous être notifié ».

**Hors périmètre**

- Création ou modification d'évènements dans les calendriers.
- Interface de tableau de bord (carte Lovelace) dédiée.
- Notifications poussées vers autre chose que des services de notification HA.

## Décisions de conception actées

Onze décisions sont prises ; elles gouvernent tout le reste du plan.

| Sujet                                   | Décision                                                                                                                                                                            |
| --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Calendriers                             | N'importe quelle entité `calendar.*`, sans dépendre du fournisseur                                                                                                                  |
| Rappels d'un évènement ponctuel         | Une liste de décalages en minutes par rapport au début (négatif = avant, 0 = début, positif = après), chacun avec son texte ; plus de distinction entre rappel et offset            |
| Rappels d'un évènement toute la journée | Une liste de jours avant la date de début (0 = jour même), envoyés à une heure choisie, chacun avec son texte                                                                       |
| Évènement de plusieurs jours            | Rappels calculés depuis le premier jour ; notification « jour même » uniquement au début                                                                                            |
| Textes                                  | Substitution simple de marqueurs entre accolades (`{event_name}`, `{event_date}` et quelques autres) ; un texte par rappel, plus trois textes globaux : `ongoing`, `past`, `missed` |
| Péremption                              | Mesurée depuis le moment d'envoi de chaque étape ; même valeur pour l'avis « manqué »                                                                                               |
| Rattrapage                              | `latest_only` par défaut : seule l'étape due la plus récente est envoyée                                                                                                            |
| Retry                                   | Chaque minute jusqu'à la péremption                                                                                                                                                 |
| Suivi                                   | Par destinataire : un échec ne renvoie pas aux autres                                                                                                                               |
| Évènement supprimé ou déplacé           | Ses étapes en attente sont annulées                                                                                                                                                 |
| Groupement                              | Option : un message par évènement ou un message groupé                                                                                                                              |

## Configuration (config flow et options)

Chaque notifieur est une entrée de configuration créée depuis l'interface, modifiable ensuite par un options flow. Plusieurs notifieurs peuvent coexister, par exemple un par calendrier. **\[Déduit\]** : le modèle config flow / options flow est le mécanisme standard de HA pour les intégrations configurables en interface ; je ne l'ai pas revérifié ici.

| Champ                 | Type                                         | Défaut proposé                                      | Rôle                                                                                    |
| --------------------- | -------------------------------------------- | --------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `calendar_entity`     | entité `calendar.*`                          | aucun                                               | Calendrier surveillé                                                                    |
| `recipients`          | liste de services de notification            | aucun                                               | Destinataires des messages                                                              |
| `fallback_recipients` | liste, optionnelle                           | vide                                                | Reçoivent l'avis « manqué » immédiatement                                               |
| `reminders`           | liste de paires (décalage en minutes, texte) | `-15` et `0`, avec les textes de la section Statuts | Rappels des évènements ponctuels ; négatif = avant le début, 0 = début, positif = après |
| `all_day_mode`        | ignorer ou notifier                          | notifier                                            | Traitement des évènements toute la journée                                              |
| `all_day_time`        | heure HH:MM                                  | 08:00                                               | Heure d'envoi pour ces évènements                                                       |
| `all_day_reminders`   | liste de paires (jours avant, texte)         | `1` et `0`                                          | Rappels des évènements toute la journée ; 0 = jour même                                 |
| `expiry_minutes`      | entier                                       | 30                                                  | Péremption de chaque étape et de l'avis « manqué »                                      |
| `group`               | booléen                                      | non                                                 | Grouper les étapes dues en un message par destinataire                                  |
| `catch_up`            | `latest_only` ou `all`                       | `latest_only`                                       | Comportement quand plusieurs étapes sont dues en même temps                             |
| `texts`               | trois textes                                 | voir section Statuts                                | `ongoing`, `past`, `missed`                                                             |

Les valeurs par défaut sont des propositions, à valider.

**Validations à l'enregistrement**

- `expiry_minutes` strictement positif.
- Décalages uniques dans `reminders` ; jours uniques et positifs ou nuls dans `all_day_reminders`.
- Chaque texte n'utilise que des marqueurs connus (liste dans la section Statuts) ; sinon refus à l'enregistrement.
- `recipients` non vide ; chaque service existe au moment de la configuration.
- Une modification de la configuration recharge l'entrée sans perdre le stock en attente.

## Modèle de données et stockage persistant

Tout l'état tient dans un fichier de stockage HA par notifieur, écrit après chaque changement d'état important, pour survivre aux redémarrages. **\[Déduit\]** : j'utiliserais `homeassistant.helpers.storage.Store`, avec un numéro de version de schéma pour les migrations futures ; l'API exacte reste à vérifier dans la documentation développeur.

| Structure                        | Clé                                    | Contenu                                                                                                                                       | Durée de vie                                   |
| -------------------------------- | -------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| `pending` (stock)                | `event_key` + `step_id` + destinataire | `notify_at`, `expire_at`, `attempts`, `last_error`, `last_attempt_at`, copie de l'évènement (titre, description, lieu, début, fin, `all_day`) | Jusqu'à l'envoi, l'annulation ou la péremption |
| `ledger` (historique des envois) | `event_key` + `step_id` + destinataire | Date d'envoi                                                                                                                                  | Jusqu'à `expire_at` de l'étape, puis purge     |
| `missed` (avis manqués)          | destinataire + `event_key` + `step_id` | Copie de l'évènement, `created_at`, `expire_at`, `attempts`                                                                                   | Une péremption après la création               |
| `meta`                           | néant                                  | Version de schéma, date du dernier scan réussi                                                                                                | Permanente                                     |

**Clé d'évènement (`event_key`)**

- Calendrier + `uid` + `recurrence_id` + début + fin, quand l'`uid` existe dans la réponse du calendrier. **\[Déduit\]** : je n'ai pas vérifié que `calendar.get_events` renvoie ces champs.
- Sans `uid` : empreinte (md5 tronquée) du calendrier, du début, de la fin et du titre.
- Un changement de titre ne change pas la clé quand l'`uid` existe : pas de renotification pour une simple retouche de texte.
- Un changement d'heure change la clé : les anciennes étapes sont annulées, de nouvelles sont créées.

**Copie de l'évènement.** Elle permet de construire le message lors d'un retry même si le calendrier est momentanément indisponible.

**Écriture.** Sauvegarde immédiate après un envoi réussi, sauvegarde différée de quelques secondes pour les autres changements. En cas de plantage entre l'envoi et la sauvegarde, un doublon est possible, jamais une perte : la garantie visée est « au moins une fois ».

## Génération des étapes de notification

Chaque évènement débouche sur une liste d'étapes, chacune avec son moment d'envoi `notify_at` et son échéance `expire_at = notify_at + expiry_minutes`. Les étapes sont recalculées à chaque scan à partir de l'évènement lu, donc une modification du calendrier se répercute sans état supplémentaire.

**Évènement ponctuel** (début `S` avec fuseau horaire)

| Entrée de `reminders` | Identifiant | `notify_at`            | Texte employé     |
| --------------------- | ----------- | ---------------------- | ----------------- |
| `-1440`               | `o-1440`    | `S` moins 1440 minutes | Texte de l'entrée |
| `-15`                 | `o-15`      | `S` moins 15 minutes   | Texte de l'entrée |
| `0`                   | `o0`        | `S`                    | Texte de l'entrée |
| `30`                  | `o30`       | `S` plus 30 minutes    | Texte de l'entrée |

**Évènement toute la journée** (date de début `D`, fuseau de HA)

| Entrée de `all_day_reminders` | Identifiant | `notify_at`                              | Texte employé     |
| ----------------------------- | ----------- | ---------------------------------------- | ----------------- |
| `2`                           | `d2`        | date `D` moins 2 jours, à `all_day_time` | Texte de l'entrée |
| `1`                           | `d1`        | date `D` moins 1 jour, à `all_day_time`  | Texte de l'entrée |
| `0`                           | `d0`        | date `D`, à `all_day_time`               | Texte de l'entrée |

**Règles**

- Chaque entrée de liste produit une étape. Deux entrées ne peuvent pas avoir le même décalage (la configuration le refuse) : un évènement n'a donc jamais deux étapes au même instant.
- `all_day_mode = ignorer` ne produit aucune étape pour les évènements toute la journée ; ceux-ci n'utilisent pas `reminders`.
- Un évènement de plusieurs jours est traité à partir de son premier jour ; `d0` ne se répète pas les jours suivants.
- Un décalage positif envoie après le début ; le statut est calculé à l'envoi (section Statuts).
- Les jours sont comptés en dates calendaires locales, jamais en tranches de 24 heures, pour rester exact au changement d'heure. Une heure inexistante (saut de printemps) décale l'envoi à l'heure valide suivante ; une heure doublée (automne) prend la première occurrence. **\[Déduit\]** : à confirmer par un test sur les dates de bascule.

**Exemples** (`reminders = [-1440, -15, 0]`, `all_day_time = 08:00`)

- « Entretien individuel 2026 » à 14:00 : rappel la veille à 14:00, rappel à 13:45, début à 14:00.
- Évènement toute la journée le 12 décembre avec `all_day_reminders = [2, 0]` : rappel le 10 décembre à 08:00, jour même le 12 à 08:00.

**Fenêtre de lecture du calendrier.** Vers l'avant : le plus grand entre l'avance maximale d'un décalage négatif de `reminders` et (le plus grand `days_before` + 1) jours. Vers l'arrière : `expiry_minutes` plus le plus grand décalage positif. **\[Déduit\]** : je suppose que `calendar.get_events` renvoie aussi les évènements qui chevauchent la fenêtre ; la documentation que j'ai lue ne détaille pas ses paramètres.

## Boucle de traitement chaque minute

Chaque passage lit le calendrier, met à jour le stock, applique rattrapage et péremption, puis envoie ; un envoi réussi sort du stock, un échec y reste et repart à la minute suivante.

&#91;embedded content: boucle d'un passage · 2 décisions, 1 boucle de retry\]

Si la lecture du calendrier échoue, le passage n'envoie que le stock existant, sans rien supprimer.

**Déroulé d'un passage, pour un notifieur**

1. Verrou : si un passage précédent tourne encore, on saute celui-ci.
2. Lecture : on demande les évènements de la fenêtre (section Génération des étapes) pour l'entité `calendar.*`.
3. Mise à jour du stock, si la lecture a réussi : pour chaque évènement, on calcule la clé et les étapes ; on ajoute celles dues (`notify_at ≤ now < expire_at`) absentes du stock et de l'historique ; on annule les étapes en stock dont l'évènement a disparu de la fenêtre.
4. Rattrapage, péremption et avis : on applique les règles de la section Péremption, rattrapage et avis « manqué ».
5. Envoi : par destinataire, groupé ou non selon `group` ; chaque message est rendu avec le statut calculé à cet instant ; l'appel au service de notification est bloquant, avec un délai maximal.
6. Résultat : succès = retrait du stock, écriture dans l'historique, sauvegarde immédiate, évènement `calendar_notifier_sent` ; échec = `attempts` + 1, `last_error`, évènement `calendar_notifier_failed`, nouvel essai au passage suivant.
7. Clôture : purge de l'historique, mise à jour de `last_scan_at` si la lecture a réussi, mise à jour des capteurs.

## Statuts, modèles de texte et variables

Le statut d'un évènement est calculé au moment de chaque envoi, jamais à la création de l'étape : un message en retard doit dire ce qui est vrai maintenant.

**Statut**

| Statut   | Condition           | Texte employé                                                                                                                      |
| -------- | ------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| Futur    | `now < début`       | Texte de l'entrée de rappel                                                                                                        |
| En cours | `début ≤ now < fin` | Texte de l'entrée si son décalage est 0 ou positif (ou `0` jour) ; pour un rappel négatif arrivé en retard, texte global `ongoing` |
| Passé    | `now ≥ fin`         | Texte global `past`                                                                                                                |

Pour un évènement toute la journée, le début est minuit local de la date de début et la fin minuit local de la date de fin. **\[Déduit\]** : je suppose que la date de fin est exclusive, comme en iCalendar ; à vérifier sur un vrai résultat de `calendar.get_events`.

**Textes** (substitution simple des marqueurs entre accolades, modifiables ; exemples français). Chaque rappel porte son propre texte, par exemple « L'événement '{event_name}' se déroulera dans {event_date}. » ou « Dans {event_date} ce sera l'anniversaire de {event_name}. »

| Texte                                        | Utilisé pour                         | Défaut proposé                                             |
| -------------------------------------------- | ------------------------------------ | ---------------------------------------------------------- |
| Entrée de `reminders` ou `all_day_reminders` | Un texte par rappel, saisi avec lui  | L'événement '{event_name}' se déroulera dans {event_date}. |
| Entrée de décalage 0 (ou jour même)          | Début de l'évènement                 | L'événement '{event_name}' commence.                       |
| `ongoing`                                    | Rappel négatif arrivé après le début | L'événement '{event_name}' a commencé il y a {event_date}. |
| `past`                                       | Étape arrivée après la fin           | L'événement '{event_name}' est terminé.                    |
| `missed`                                     | Avis de notification manquée         | L'événement '{event_name}' n'a pas pu vous être notifié.   |

**Variables disponibles dans tous les modèles**

- `{event_name}` : titre de l'évènement.
- `{event_date}` : délai entre l'envoi et le début, écrit en toutes lettres (« 15 min », « 1 h 30 », « 2 jours ») ; après le début, le délai écoulé. **\[Déduit\]** : c'est mon interprétation de vos exemples (« dans {event_date} »).
- `{event_start}` et `{event_end}` : début et fin en date et heure locales (date seule pour un évènement toute la journée).
- `{event_description}` et `{event_location}` : champs de l'évènement, vides s'ils manquent.
- `{calendar_name}` : nom d'affichage de l'entité.
- `{days_until}`, `{minutes_until}`, `{minutes_ago}` : valeurs numériques brutes.
- `{status}` : `future`, `ongoing` ou `past`.

**Titre de la notification.** Un texte de titre est prévu avec les mêmes marqueurs ; par défaut, le titre du calendrier.

**Groupement.** Avec `group = oui`, chaque destinataire reçoit un message par passage de la boucle : une ligne par étape due, produite par le texte de chaque entrée, jointes par un saut de ligne. Avec `group = non`, une notification par étape.

**Sécurité du texte.** Un marqueur inconnu est refusé à l'enregistrement de la configuration. À l'exécution, une valeur absente (une description vide, par exemple) devient un texte vide, et aucun texte ne peut bloquer l'envoi. **\[Déduit\]** : la substitution simple n'exécute aucun code, contrairement à un modèle Jinja ; c'est un choix de conception, à valider.

## Péremption, rattrapage et avis « manqué »

Une étape non livrée à son échéance `expire_at` est abandonnée ; l'utilisateur en est alors informé par un avis, une seule fois, sans jamais recevoir de message périmé.

**Cycle de vie d'une étape, par destinataire**

| État         | On y entre quand                                                                     | On en sort quand                                     |
| ------------ | ------------------------------------------------------------------------------------ | ---------------------------------------------------- |
| `pending`    | `notify_at ≤ now < expire_at` et l'étape n'est ni dans le stock ni dans l'historique | Envoi réussi, annulation, remplacement ou péremption |
| `sent`       | Envoi réussi                                                                         | Purge de l'historique à `expire_at`                  |
| `superseded` | Une étape plus récente du même évènement est due ou déjà livrée (rattrapage)         | Purge de l'historique                                |
| `cancelled`  | L'évènement a disparu du calendrier ou sa clé a changé                               | Immédiat                                             |
| `expired`    | `now ≥ expire_at` sans livraison                                                     | Création d'un avis, puis purge                       |

**Rattrapage (`catch_up = latest_only`)**

- Pour un même évènement et un même destinataire, seule l'étape due non expirée dont `notify_at` est le plus récent est envoyée.
- Toute étape antérieure à une étape déjà livrée est marquée `superseded` : elle n'est pas envoyée et ne produit pas d'avis.
- Avec `catch_up = all`, toutes les étapes dues sont envoyées dans l'ordre de `notify_at`.

**Avis « n'a pas pu vous être notifié »**

1. Une étape passe en `expired` alors qu'aucune étape du même évènement n'a été livrée à ce destinataire. **\[Proposition à valider\]** : un rappel manqué alors qu'un autre a été reçu ne justifie pas d'avis.
2. Un avis est créé dans `missed`, avec une durée de vie `expiry_minutes` à partir de sa création.
3. Les `fallback_recipients`, s'il y en a, le reçoivent immédiatement.
4. Le destinataire d'origine le reçoit dès que son canal refonctionne, avec un essai par minute.
5. Plusieurs avis du même destinataire présents en même temps sont regroupés en un message listant les évènements.
6. Passé sa durée de vie, l'avis est abandonné : trace dans les journaux et évènement HA `calendar_notifier_expired`.

**Limite connue.** Un évènement peut rester ignoré jusqu'à deux fois `expiry_minutes` après son moment d'envoi (l'étape, puis l'avis). Passé ce délai, l'utilisateur ne saura pas qu'il a été manqué, sauf via les destinataires de secours.

**Interruption de HA.** Une panne plus longue que `expiry_minutes` pourrait faire sortir des évènements de la fenêtre de lecture sans trace. Pour l'éviter, la fenêtre arrière s'étend jusqu'à `meta.last_scan_at`, avec un plafond de 7 jours **\[proposition à valider\]**. Les étapes déjà expirées de cette zone créent directement un avis groupé, sans passer par l'envoi de messages périmés.

## Cas limites

Chaque cas ci-dessous a un comportement décidé ; ceux marqués « à tester » dépendent de détails de HA ou du fournisseur de calendrier que je n'ai pas vérifiés.

| Cas                                             | Comportement retenu                                                                                                                                                                                                 | Statut                                                                |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| Calendrier indisponible ou erreur de lecture    | Le passage saute la lecture ; rien n'est supprimé du stock ; les envois du stock continuent avec la copie de l'évènement                                                                                            | **\[Déduit\]**                                                        |
| Évènement supprimé ou déplacé                   | Étapes en attente annulées, seulement si la lecture a réussi et que la fenêtre devrait le contenir                                                                                                                  | **\[Déduit\]**                                                        |
| Évènement modifié (heure)                       | Nouvelle clé, nouvelles étapes ; anciennes annulées                                                                                                                                                                 | **\[Déduit\]**                                                        |
| Évènement modifié (titre seul)                  | Pas de renotification quand l'`uid` existe ; le titre à jour est repris à l'envoi                                                                                                                                   | **\[Déduit\]**                                                        |
| Évènement récurrent                             | Chaque occurrence est un évènement distinct (clé avec `recurrence_id` ou début)                                                                                                                                     | À tester                                                              |
| Toute la journée avec CalDAV                    | Un utilisateur du forum HA signale que des évènements toute la journée ne sont pas renvoyés à la bonne heure par certains serveurs CalDAV ; à tester sur le calendrier réel                                         | À tester                                                              |
| Changement d'heure (DST)                        | Dates calendaires locales ; heure inexistante décalée, heure doublée prise une fois                                                                                                                                 | À tester                                                              |
| Décalages identiques                            | Refusé à l'enregistrement de la configuration                                                                                                                                                                       | Conception                                                            |
| Décalage positif                                | Envoi après le début ; texte de l'entrée employé tant que l'évènement n'est pas terminé, sinon texte global `past`                                                                                                  | Conception                                                            |
| Création tardive d'un évènement                 | Si `notify_at` est passé mais non expiré, l'étape est envoyée ; sinon ignorée                                                                                                                                       | Conception                                                            |
| Service de notification supprimé                | L'envoi échoue ; erreur journalisée ; l'avis « manqué » passe par les destinataires de secours                                                                                                                      | **\[Déduit\]**                                                        |
| Titre ou description très long                  | Tronqué à une taille sûre avant envoi (limite exacte à définir selon le service)                                                                                                                                    | Conception                                                            |
| Envoi bloqué sans réponse                       | Délai maximal par envoi ; au-delà, échec compté et retry à la minute suivante                                                                                                                                       | Conception                                                            |
| Deux passages simultanés                        | Un verrou empêche le chevauchement ; un passage trop long fait sauter le suivant                                                                                                                                    | Conception                                                            |
| Démarrage de HA                                 | Premier passage immédiat au démarrage ; les services de notification peuvent ne pas être prêts, le retry couvre ce cas                                                                                              | **\[Déduit\]**                                                        |
| Évènement de plusieurs jours (toute la journée) | Étapes calculées depuis le premier jour uniquement                                                                                                                                                                  | Décidé                                                                |
| Calendrier lu seulement toutes les 15 minutes   | La doc officielle indique que le déclencheur `calendar` lit les calendriers toutes les 15 minutes ; la fréquence de rafraîchissement de l'entité déterminera quand un nouvel évènement devient visible pour ce plan | **\[Vérifié\]** pour le déclencheur, **\[Déduit\]** pour l'impact ici |

## Exposition dans HA : capteurs, services, évènements

L'intégration expose son état pour que l'utilisateur voie ce qui est en attente, déclenche une action manuelle et réagisse aux échecs dans ses propres automatisations. **\[Déduit\]** : les noms ci-dessous sont des propositions ; ils suivent les conventions courantes de HA sans avoir été comparés à la documentation développeur.

**Entités (par notifieur)**

| Entité                               | Valeur                                                | Attributs                                              |
| ------------------------------------ | ----------------------------------------------------- | ------------------------------------------------------ |
| Capteur « Étapes en attente »        | Nombre d'étapes dans `pending`                        | Liste résumée (titre, étape, destinataire, tentatives) |
| Capteur « Dernière erreur »          | Texte de la dernière erreur d'envoi                   | Date, destinataire, étape                              |
| Capteur « Dernier envoi réussi »     | Horodatage                                            | Évènement et étape                                     |
| Capteur binaire « Problème d'envoi » | Actif quand une étape a échoué et est encore retentée | Nombre d'étapes concernées                             |

**Services (actions)**

| Action                                | Effet                                           |
| ------------------------------------- | ----------------------------------------------- |
| `calendar_notifier.run_now`           | Lance un passage immédiat                       |
| `calendar_notifier.resend`            | Remet une étape au stock (utile pour tester)    |
| `calendar_notifier.clear_queue`       | Vide le stock en attente, sans avis             |
| `calendar_notifier.test_notification` | Envoie un message d'essai à chaque destinataire |

**Évènements du bus HA**, utilisables dans les automatisations de l'utilisateur

- `calendar_notifier_sent` : une étape a été livrée (données : évènement, étape, destinataire).
- `calendar_notifier_failed` : un envoi a échoué, un nouvel essai suivra.
- `calendar_notifier_expired` : une étape ou un avis a été abandonné.

**Diagnostics.** Une page de diagnostics téléchargeable résume la configuration (sans les noms de services secrets) et la taille du stock, pour faciliter le support.

## Structure du code

La logique métier (calcul des étapes, rattrapage, péremption) vit dans des modules purs, sans import de HA, pour être testés vite et sans instance HA. Le reste est une fine couche d'adaptation. **\[Déduit\]** : l'organisation en `custom_components/calendar_notifier/` suit la convention des intégrations personnalisées, sans vérification dans cette session.

| Fichier                                                        | Rôle                                                                            | Dépend de HA |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------- | ------------ |
| `manifest.json`                                                | Domaine, nom, version, `config_flow: true`                                      | oui          |
| `const.py`                                                     | Constantes et valeurs par défaut                                                | non          |
| `models.py`                                                    | Structures : évènement, étape, élément en attente, avis manqué                  | non          |
| `planner.py`                                                   | Génération des étapes, calcul de `notify_at` et `expire_at`, statuts            | non          |
| `catchup.py`                                                   | Rattrapage, remplacement, décision d'avis manqué                                | non          |
| `store.py`                                                     | Lecture et écriture du stockage, migrations de schéma                           | oui          |
| `calendar_reader.py`                                           | Lecture des évènements de la fenêtre et normalisation (dates, toute la journée) | oui          |
| `templates.py`                                                 | Substitution des marqueurs, formatage du délai, validation des textes           | oui          |
| `sender.py`                                                    | Envoi par destinataire, regroupement, délai maximal, erreurs                    | oui          |
| `coordinator.py`                                               | Boucle d'une minute, verrou, orchestration d'un passage                         | oui          |
| `config_flow.py`                                               | Config flow et options flow, validations                                        | oui          |
| `sensor.py`, `binary_sensor.py`                                | Entités exposées                                                                | oui          |
| `services.yaml` et gestionnaires                               | Actions `run_now`, `resend`, `clear_queue`, `test_notification`                 | oui          |
| `diagnostics.py`                                               | Page de diagnostics                                                             | oui          |
| `strings.json`, `translations/fr.json`, `translations/en.json` | Textes de l'interface                                                           | oui          |
| `hacs.json`                                                    | Métadonnées HACS, si publication                                                | non          |

**Interfaces avec HA** (**\[Déduit\]**, à vérifier avant d'écrire le code)

- Lecture du calendrier par l'action `calendar.get_events` avec réponse ; seule l'existence de cette action est vérifiée, pas ses paramètres.
- Envoi par l'action du service de notification choisi, en mode bloquant pour que l'exception remonte en cas d'échec.
- Planification par un minuteur d'intervalle de 60 secondes, annulé à la décharge de l'entrée.
- Stockage par le gestionnaire de stockage de HA.

**Sens des dépendances.** `coordinator` appelle `calendar_reader`, `planner`, `catchup`, `sender`, `store`, jamais l'inverse ; `planner` et `catchup` ne connaissent ni HA ni le stockage, ils reçoivent des données et rendent des décisions.

## Stratégie de tests

Les tests couvrent d'abord la logique pure, où vivent presque tous les risques, puis l'intégration dans HA, puis un essai réel sur le calendrier de l'utilisateur. **\[Déduit\]** : j'utiliserais `pytest` avec le paquet de test des intégrations personnalisées de HA ; je ne l'ai pas revérifié.

**Niveau 1 : unitaires sur la logique pure** (`planner`, `catchup`)

- Génération des étapes : ponctuel, toute la journée, multi-jours, décalages négatif, nul et positif, rappels multiples, doublons refusés.
- Changement d'heure : bascule de printemps et d'automne, rappel en jours qui traverse la bascule, heure d'envoi inexistante ou doublée.
- Statut : futur, en cours, passé, avec fin exclusive pour les évènements toute la journée.
- Péremption : étape à la seconde avant et après `expire_at`.
- Rattrapage : `latest_only` avec trois étapes dues, `all`, étape antérieure à une étape livrée.
- Avis manqué : déclenché sans aucune livraison, non déclenché si une autre étape a été livrée.

**Niveau 2 : intégration dans HA** (faux calendrier, faux service de notification, horloge simulée)

- Un destinataire sur trois échoue : seul celui-là est retenté, les deux autres ne reçoivent pas de doublon.
- Retry sur plusieurs minutes, puis succès, puis abandon à la péremption.
- Redémarrage au milieu d'un retry : l'état revient du stockage et l'envoi reprend.
- Panne de plusieurs heures : avis groupé, pas de messages périmés.
- Calendrier indisponible pendant plusieurs passages : rien n'est supprimé.
- Évènement supprimé ou déplacé après création de ses étapes.
- Groupement activé et désactivé, marqueur inconnu dans un texte, valeur manquante à l'exécution.
- Config flow : validations, options flow, rechargement sans perte du stock.

**Niveau 3 : essai réel**

- Coller le résultat réel de `calendar.get_events` pour un évènement ponctuel, un évènement toute la journée, un récurrent et un multi-jours, afin de confirmer les formats supposés (type de la date de début, fin exclusive, présence de `uid`).
- Une semaine d'usage en parallèle de l'automatisation actuelle, en comparant les notifications reçues.
- Une coupure volontaire de HA pendant un évènement, pour valider le rattrapage et l'avis.

**Critère de fin.** Aucun doublon, aucune perte et aucun message périmé sur l'ensemble de ces scénarios.

## Jalons de réalisation

Le travail se fait en sept étapes ordonnées, avec trois portes de validation qui conditionnent la suite.

&#91;embedded content: feuille de route · 7 étapes, 3 portes\]

Aucune date n'est fixée : l'ordre et les portes comptent plus que le calendrier. La première étape, qui consiste à coller le résultat réel de `calendar.get_events` pour un évènement ponctuel, un évènement toute la journée, un récurrent et un multi-jours, peut se faire dès maintenant et lever la plupart des hypothèses de la section précédente. Une publication sur HACS, si elle est voulue, vient après la dernière porte.

## Hypothèses non vérifiées, risques et questions restantes

Peu de choses ont été vérifiées dans des sources ; l'essentiel du plan reste de la conception à valider par l'écriture du code et par des essais réels.

**Ce qui est vérifié**

- Le déclencheur d'automatisation `calendar` accepte `event` (`start` ou `end`), `entity_id` et un `offset` optionnel ; les calendriers sont lus toutes les 15 minutes ([documentation officielle](https://www.home-assistant.io/integrations/calendar/)).
- L'action `calendar.get_events` existe, « récupère les évènements d'un calendrier dans une plage de dates » et renvoie des données ; ses paramètres ne sont pas détaillés sur cette page ([documentation officielle](https://www.home-assistant.io/integrations/calendar/)).
- Un utilisateur du forum indique qu'un évènement ajouté ou modifié met 15 minutes à être pris en compte par HA ([fil du blueprint Calendar Notifications & Actions](https://community.home-assistant.io/t/calendar-notifications-actions/612326?page=21)).
- Un utilisateur du forum signale un bug de CalDAV avec les évènements toute la journée, le serveur ne les renvoyant pas à la bonne heure ([même fil, page 15](https://community.home-assistant.io/t/calendar-notifications-actions/612326?page=15)). Je n'ai pas contrôlé le ticket cité.
- Aucune intégration existante trouvée par deux recherches ne fait à la fois rattrapage après panne, retry par destinataire et notification d'évènements de calendrier. Ce n'est pas une preuve d'absence. Deux projets proches : [Fiendishly Good Reminders](https://community.home-assistant.io/t/fiendishly-good-reminders-proper-voice-reminders-that-fire-on-time/1024267), dont les rappels persistants sont livrés au redémarrage mais qui gère ses propres rappels et non, d'après l'extrait lu, vos calendriers, et [Calendar Bridge](https://community.home-assistant.io/t/custom-integration-calendar-bridge-native-reminders-and-recurring-google-caldav-events/1024874), qui crée des rappels natifs Google ou CalDAV.

**Hypothèses à confirmer avant ou pendant l'écriture**

| Hypothèse                                                                                                       | Comment la confirmer                                                         |
| --------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| `calendar.get_events` accepte une plage de dates et renvoie le début, la fin, le titre, la description, le lieu | Lancer l'action dans les outils de développement sur le vrai calendrier      |
| La réponse contient `uid` et `recurrence_id`                                                                    | Même test, y compris sur un évènement récurrent                              |
| Un évènement toute la journée a une date de début sans heure, et une fin exclusive                              | Même test, sur un évènement toute la journée d'un jour et de plusieurs jours |
| `get_events` renvoie les évènements qui chevauchent la plage                                                    | Test avec un évènement commencé avant le début de la plage                   |
| Les services `notify.*` lèvent une exception en cas d'échec d'envoi en mode bloquant                            | Test avec un service supprimé ou un appareil absent                          |
| Un téléphone hors ligne ne fait pas échouer l'appel de notification                                             | Test avec l'application mobile en mode avion                                 |
| Le gestionnaire de stockage, le config flow et le découpage en fichiers suivent les pratiques actuelles de HA   | Lire la documentation développeur de la version de HA installée              |
| Les conversions de dates et de fuseaux gardent la bonne heure lors des changements d'heure                      | Tests de niveau 1 sur les dates de bascule                                   |

**Risques**

- Calendrier distant avec un rafraîchissement lent ou des évènements toute la journée mal renvoyés : l'intégration ne peut pas faire mieux que la donnée qu'elle lit.
- Changement d'API de HA entre versions : le code d'adaptation est volontairement mince et isolé.
- Un message qui n'arrive pas sans que le service de notification ne signale d'erreur (téléphone hors ligne, jeton expiré) : invisible pour l'intégration ; les destinataires de secours réduisent ce risque, sans le supprimer.
- Surcharge de messages après une longue panne : limitée par `latest_only` et par le regroupement des avis.

**Points à trancher**

- Destinataires : services de notification HA saisis par nom, ou entités `person` converties en appareils ? Le plan suppose les services.
- Veut-on des destinataires de secours ? Le plan les rend optionnels.
- Valeurs par défaut proposées (péremption 30 minutes, rappel 08:00, textes en français) à valider.
- Deux propositions à valider : pas d'avis si une autre étape du même évènement est livrée ; fenêtre arrière plafonnée à 7 jours après une interruption.
- Publication sur HACS ou usage personnel uniquement.
- Type réel du calendrier (Google, CalDAV, local), à découvrir au premier essai.
