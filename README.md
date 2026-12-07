# Y-MOTORS
## README.md — Cahier des charges fonctionnel, technique et architectural

**Nom du projet :** Y-Motors  
**Nature :** Application web de marketplace automobile et de mise en relation professionnelle  
**Écosystème :** Y-Projects  
**Service IA externe :** Y-GPU  
**Version du document :** 1.0  
**Statut :** Spécification de référence pour la conception et l'implémentation  
**Langue de référence :** Français  
**Devise initiale :** Franc CFA (XOF)  
**Zone de lancement envisagée :** Sénégal  

---

# TABLE DES MATIÈRES

1. Présentation générale
2. Vision et objectifs
3. Périmètre fonctionnel
4. Architecture générale
5. Principes fondamentaux de conception
6. Gestion des utilisateurs et authentification
7. Les quatre catégories de professionnels
8. Gestion des boutiques
9. Gestion des véhicules
10. Gestion des pièces détachées
11. Gestion des chauffeurs
12. Gestion des mécaniciens
13. Gestion commerciale et forfaits
14. Moteur de recherche et classement
15. Page d'accueil
16. Gestion des disponibilités
17. Système de demandes et de mise en relation
18. Messagerie interne
19. Géolocalisation
20. Système de confiance et de réputation
21. Validation intelligente par Y-GPU
22. Assistant conversationnel par Y-GPU
23. Notifications
24. Gestion des réservations et transactions
25. Système de favoris et comparaisons
26. Historique des véhicules
27. Gestion des devis et négociations
28. Tableau de bord des professionnels
29. Administration générale
30. Statistiques et indicateurs
31. Modèle conceptuel des données
32. Architecture des API
33. Communication avec Y-GPU
34. Sécurité et protection des données
35. Gestion des erreurs et résilience
36. Architecture de déploiement
37. Performances et évolutivité
38. Tests et validation
39. Phasage de développement
40. Critères d'acceptation
41. Décisions restant à formaliser

---

# 1. PRÉSENTATION GÉNÉRALE

Y-Motors est une application web destinée à centraliser les activités liées à l'automobile, aux véhicules motorisés, aux pièces détachées et aux services professionnels associés.

La plateforme doit permettre à des particuliers et à des professionnels de rechercher des véhicules, des pièces détachées et des prestataires spécialisés.

Elle doit également permettre aux professionnels de présenter leurs activités, gérer leurs boutiques, publier leurs produits, gérer leurs disponibilités et interagir avec leurs clients.

Y-Motors couvre principalement cinq domaines :

- Achat et vente de véhicules.
- Location de véhicules.
- Vente de pièces détachées.
- Recherche et mise en relation avec des chauffeurs.
- Recherche et mise en relation avec des mécaniciens.

La plateforme repose sur quatre catégories de comptes professionnels :

1. Concessionnaire.
2. Vendeur de pièces détachées.
3. Chauffeur.
4. Mécanicien.

Les concessionnaires et les vendeurs de pièces détachées disposent d'une architecture fonctionnelle similaire : profil professionnel, boutiques, catalogue de produits et gestion commerciale.

Les chauffeurs et les mécaniciens disposent également d'une architecture similaire : profil professionnel, expériences, formations et réputation.

Y-Motors doit être conçu comme une plateforme modulaire, capable d'évoluer sans nécessiter une réécriture complète de son architecture.

# 2. VISION ET OBJECTIFS

## 2.1 Objectif principal

Créer un environnement centralisé permettant à toute personne de trouver facilement un véhicule, une pièce détachée ou un professionnel de l'écosystème automobile.

## 2.2 Objectifs secondaires

- Faciliter la visibilité des concessionnaires.
- Donner aux vendeurs de pièces détachées un espace commercial indépendant.
- Permettre aux chauffeurs de présenter un CV professionnel dynamique.
- Permettre aux mécaniciens de présenter leurs compétences.
- Faciliter les recherches géographiques.
- Améliorer la confiance entre les utilisateurs.
- Faciliter les échanges entre clients et professionnels.
- Proposer un système de forfaits commerciaux.
- Automatiser le contrôle de cohérence des publications grâce à Y-GPU.
- Mettre à disposition un assistant conversationnel intelligent.
- Produire des statistiques commerciales exploitables.

## 2.3 Positionnement

Y-Motors n'est pas uniquement un site de petites annonces.

C'est une marketplace spécialisée associant :

- Un catalogue de produits.
- Un annuaire professionnel.
- Un système de mise en relation.
- Un système de gestion commerciale.
- Un système de réservation et de disponibilité.
- Un système de validation intelligente.
- Un assistant conversationnel.

# 3. PÉRIMÈTRE FONCTIONNEL

Le système est organisé autour des grands modules suivants.

| Module | Responsabilité |
|---|---|
| Authentication | Inscription, connexion, sessions |
| User Management | Gestion des comptes et profils |
| Dealer Management | Gestion des concessionnaires |
| Parts Management | Gestion des vendeurs de pièces |
| Driver Management | Gestion des chauffeurs |
| Mechanic Management | Gestion des mécaniciens |
| Shop Management | Création et gestion des boutiques |
| Vehicle Management | Publication des véhicules |
| Product Management | Publication des pièces |
| Subscription Management | Forfaits et quotas |
| Search Engine | Recherche et classement |
| Availability Management | Disponibilités |
| Booking Management | Réservations |
| Messaging | Conversations entre utilisateurs |
| Trust Management | Vérifications et réputation |
| Geolocation | Recherche géographique |
| Notification | Notifications |
| AI Validation | Analyse par Y-GPU |
| AI Conversation | Assistant par Y-GPU |
| Administration | Gestion centrale |
| Analytics | Statistiques |

Chaque module doit posséder une responsabilité clairement délimitée.

Les interactions entre modules doivent passer par des services applicatifs ou des interfaces internes définies, et non par des accès directs non contrôlés aux données d'un autre module.

# 4. ARCHITECTURE GÉNÉRALE

## 4.1 Séparation des responsabilités

Y-Motors et Y-GPU sont deux systèmes indépendants.

Y-Motors possède et contrôle l'ensemble de la logique métier de l'application.

Y-GPU fournit exclusivement deux services :

1. Validation intelligente des éléments soumis par Y-Motors.
2. Génération et gestion des réponses conversationnelles.

**Y-GPU ne doit jamais devenir le gestionnaire métier de Y-Motors.**

Il ne doit notamment pas gérer :

- Les comptes.
- Les boutiques.
- Les forfaits.
- Les quotas.
- Les prix.
- Les réservations.
- Les paiements.
- Les disponibilités.
- Les autorisations.
- Les transactions.
- Les règles de publication.

Toutes ces responsabilités appartiennent exclusivement à Y-Motors.

## 4.2 Architecture logique

```text
                         UTILISATEURS
                              |
                              |
                     APPLICATION WEB
                              |
                              |
                         Y-MOTORS
                              |
          +-------------------+-------------------+
          |                   |                   |
     AUTHENTICATION       BUSINESS LOGIC       INTERFACE
          |                   |                   |
          |           +-------+-------+           |
          |           |       |       |           |
          |        VEHICLES  SHOPS  SERVICES       |
          |           |       |       |           |
          |           +-------+-------+           |
          |                   |                   |
          |              DATABASE                 |
          |                   |                   |
          +-------------------+-------------------+
                              |
                     EXTERNAL SERVICE API
                              |
                            Y-GPU
                              |
                  +-----------+-----------+
                  |                       |
             VALIDATION              CONVERSATION
                  |                       |
                  |                       |
             ANALYSIS RESULT         MODEL RESPONSE
                  |                       |
                  +-----------+-----------+
                              |
                           Y-MOTORS
```

## 4.3 Principe d'indépendance

Y-Motors doit continuer à fonctionner même lorsque Y-GPU est temporairement indisponible.

Une indisponibilité de Y-GPU peut retarder une validation ou empêcher momentanément l'utilisation de l'assistant conversationnel.

Elle ne doit pas empêcher :

- La connexion.
- L'inscription.
- La navigation.
- La consultation des annonces déjà publiées.
- La gestion des boutiques.
- La gestion des forfaits.
- La messagerie.
- Les opérations ordinaires.

Les nouvelles publications nécessitant une validation restent dans un état d'attente jusqu'au traitement prévu par les règles de Y-Motors.

# 5. PRINCIPES FONDAMENTAUX DE CONCEPTION

## 5.1 Architecture modulaire

Chaque domaine métier doit être isolé dans un module.

Un module doit exposer des services et des interfaces internes documentés.

## 5.2 Source de vérité

La base de données de Y-Motors est la source de vérité pour toutes les données de la plateforme.

Y-GPU reçoit des copies des éléments nécessaires à ses analyses.

Il ne devient pas propriétaire des données métier.

## 5.3 Séparation des données et des traitements

Les images, documents et fichiers doivent être stockés dans un système de stockage adapté.

La base de données conserve leurs références, métadonnées, propriétaires et relations.

## 5.4 Traçabilité

Chaque opération importante doit pouvoir être retracée :

- Création.
- Modification.
- Suppression.
- Validation.
- Rejet.
- Publication.
- Suspension.
- Changement de forfait.
- Réservation.
- Paiement.
- Évaluation.

## 5.5 Historisation

Les modifications importantes doivent conserver un historique exploitable.

En particulier, une validation effectuée sur une ancienne version d'une annonce ne doit jamais être considérée comme valide pour une nouvelle version modifiée.

# 6. GESTION DES UTILISATEURS ET AUTHENTIFICATION

## 6.1 Types de comptes

La plateforme doit gérer quatre rôles professionnels :

```text
DEALER
PARTS_SELLER
DRIVER
MECHANIC
```

Un compte possède un rôle principal.

Les droits d'accès doivent être définis à partir du rôle et des permissions associées.

Un compte administrateur est géré séparément.

Les comptes clients et les éventuelles fonctionnalités de connexion client devront être définis indépendamment des quatre rôles professionnels.

## 6.2 Première étape : création du compte

Le formulaire initial doit demander :

- Adresse e-mail.
- Pseudo ou nom d'utilisateur.
- Mot de passe.
- Confirmation du mot de passe.
- Type de compte professionnel.

Le nom d'utilisateur doit être unique.

L'adresse e-mail doit être unique.

Le mot de passe doit respecter une politique de sécurité configurable.

La confirmation du mot de passe doit être vérifiée avant soumission.

## 6.3 Validation de l'adresse e-mail

Après inscription :

1. Création du compte avec statut non vérifié.
2. Génération d'un jeton de vérification sécurisé.
3. Envoi d'un e-mail contenant un lien unique.
4. L'utilisateur clique sur le lien.
5. Le système vérifie le jeton.
6. L'adresse e-mail passe à l'état vérifié.
7. L'utilisateur est redirigé vers le formulaire de complément du profil.

Le jeton doit :

- Être aléatoire et sécurisé.
- Avoir une durée de validité limitée.
- Être à usage unique.
- Être invalidé après utilisation.
- Pouvoir être renouvelé si nécessaire.

## 6.4 Complément du profil

Après vérification de l'e-mail, l'utilisateur doit compléter les informations générales :

- Nom.
- Prénom.
- Adresse complète.
- Ville.
- Région ou département.
- Pays.
- Numéro de téléphone.
- Photo de profil.

Des informations complémentaires peuvent être demandées selon le rôle.

Le profil possède un état de complétion.

## 6.5 Connexion

La connexion se fait avec :

- Nom d'utilisateur.
- Mot de passe.

Le système doit vérifier les identifiants et l'état du compte.

Les comptes suspendus ou bloqués ne peuvent pas accéder aux fonctionnalités protégées.

## 6.6 Gestion des sessions

Prévoir :

- Déconnexion.
- Expiration des sessions.
- Renouvellement sécurisé.
- Révocation des sessions.
- Protection contre les tentatives répétées.
- Récupération du mot de passe par e-mail.
- Journalisation des connexions importantes.

## 6.7 Cycle de vie d'un compte

```text
CREATED
   |
   v
EMAIL_PENDING
   |
   v
EMAIL_VERIFIED
   |
   v
PROFILE_INCOMPLETE
   |
   v
ACTIVE
   |
   +----> SUSPENDED
   |
   +----> DEACTIVATED
```

Les états peuvent être complétés par des statuts de vérification professionnelle.

# 7. LES QUATRE CATÉGORIES DE PROFESSIONNELS

# 7.1 CONCESSIONNAIRE

Le concessionnaire est un professionnel qui propose des véhicules à la vente ou à la location.

Son espace comprend :

- Profil professionnel.
- Expériences.
- Formations.
- Connaissances automobiles.
- Boutiques.
- Véhicules.
- Disponibilités.
- Statistiques.
- Messagerie.
- Gestion du forfait.

## Profil du concessionnaire

Le profil doit permettre de renseigner :

- Nom et prénom.
- Photo de profil.
- Durée d'expérience.
- Connaissances dans le domaine automobile.
- Expériences professionnelles passées.
- Formations suivies.
- Coordonnées.
- Adresse.
- Informations complémentaires.

### Expériences professionnelles

Chaque expérience doit contenir :

- Date de début.
- Date de fin.
- Nom de l'employeur.
- Numéro de téléphone de l'employeur.
- Poste occupé.
- Responsable ou fonction du responsable.
- Motif du départ.
- Description éventuelle des responsabilités.

Les expériences doivent pouvoir être ajoutées et supprimées dynamiquement.

### Formations

Chaque formation doit contenir :

- Intitulé.
- Date de début.
- Date de fin.
- Description du contenu.
- Niveau de formation.

Le concessionnaire peut ajouter autant d'expériences et de formations que nécessaire.

# 7.2 VENDEUR DE PIÈCES DÉTACHÉES

Le vendeur de pièces détachées dispose d'un compte marchand.

Il doit pouvoir :

- Compléter son profil.
- Créer plusieurs boutiques.
- Ajouter des pièces détachées.
- Modifier ses pièces.
- Supprimer ou désactiver ses pièces.
- Lier ses produits à une ou plusieurs boutiques.
- Gérer ses stocks.
- Gérer ses disponibilités.
- Consulter ses statistiques.
- Gérer son forfait.

Le fonctionnement des boutiques est commun à celui des concessionnaires.

# 7.3 CHAUFFEUR

Le chauffeur possède un profil professionnel public permettant aux clients et employeurs de consulter son parcours.

Son espace doit permettre de créer un CV dynamique.

### Informations générales

- Nom.
- Prénom.
- Photo de profil.
- Coordonnées.
- Adresse.
- Informations complémentaires.

### Expériences professionnelles

Chaque expérience contient :

- Date de début.
- Date de fin.
- Numéro de téléphone de l'employeur.
- Motif du départ.
- Nom de l'employeur.
- Poste occupé.
- Responsable ou fonction du responsable.

### Formations

Chaque formation contient :

- Intitulé.
- Date de début.
- Date de fin.
- Contenu ou description.
- Niveau de formation.

Les expériences et formations doivent être ajoutables indépendamment.

### CV dynamique

Le système doit générer automatiquement une présentation structurée à partir des informations enregistrées.

Le CV doit présenter :

1. Identité.
2. Photo.
3. Coordonnées publiques.
4. Résumé professionnel.
5. Expériences.
6. Formations.
7. Évaluations.
8. Disponibilités.

Le profil public doit être consultable sans obliger le visiteur à télécharger un document.

Une génération PDF pourra être ajoutée ultérieurement.

### Évaluations

Les clients ayant utilisé les services du chauffeur et ses anciens employeurs peuvent contribuer à son évaluation, selon les règles de vérification de la plateforme.

Les évaluations doivent être historisées.

# 7.4 MÉCANICIEN

Le mécanicien dispose d'un profil professionnel similaire à celui du chauffeur.

Il doit pouvoir :

- Compléter son identité professionnelle.
- Ajouter une photo.
- Décrire ses compétences.
- Ajouter ses expériences.
- Ajouter ses formations.
- Présenter ses spécialisations.
- Déclarer ses disponibilités.
- Recevoir des demandes de service.
- Être évalué par ses clients.

Le système doit permettre d'ajouter dynamiquement les expériences et les formations.

Les champs spécifiques aux spécialisations mécaniques devront être structurés dans le module métier correspondant.

# 8. GESTION DES BOUTIQUES

## 8.1 Principe

Les concessionnaires et vendeurs de pièces détachées peuvent créer plusieurs boutiques.

Une boutique appartient à un seul compte professionnel.

Un compte professionnel peut posséder plusieurs boutiques.

## 8.2 Création d'une boutique

Informations requises :

- Nom de la boutique.
- Description.
- Adresse exacte.
- Ville.
- Région.
- Pays.
- Numéro de téléphone de contact.
- Coordonnées géographiques.
- Images éventuelles.
- Horaires d'ouverture.
- Statut de la boutique.

Chaque boutique doit disposer d'un identifiant unique.

## 8.3 Gestion indépendante

La création d'une boutique doit être indépendante de la création des produits.

Le professionnel peut :

1. Créer une boutique.
2. Enregistrer plusieurs boutiques.
3. Créer un véhicule ou une pièce indépendamment.
4. Associer le produit à une boutique.

## 8.4 Association des produits aux boutiques

Un produit peut être associé :

- À une seule boutique.
- À plusieurs boutiques.
- À toutes les boutiques du professionnel.

Cette association doit être gérée explicitement.

Un même produit ne doit pas être dupliqué simplement parce qu'il est disponible dans plusieurs boutiques.

La relation entre produits et boutiques doit être matérialisée par une table d'association.

## 8.5 Disponibilité par boutique

La disponibilité d'un produit doit pouvoir être gérée par boutique.

Pour une pièce détachée, cela comprend notamment le stock disponible.

Pour un véhicule, cela comprend notamment son statut commercial et sa disponibilité géographique.

La gestion des stocks et disponibilités ne doit pas être globalisée lorsqu'un produit est distribué dans plusieurs boutiques.

# 9. GESTION DES VÉHICULES

## 9.1 Catégories

Le catalogue doit prendre en charge plusieurs types de véhicules :

- Voitures.
- Motos.
- Tracteurs.
- Camions.
- Utilitaires.
- Autres véhicules motorisés configurables.

La structure doit être extensible.

## 9.2 Modes de commercialisation

Chaque véhicule doit pouvoir être proposé :

- À la vente.
- À la location.
- Selon les deux possibilités si le professionnel le souhaite.

Un véhicule doit disposer d'une fiche unique et d'un statut commercial clairement défini.

## 9.3 Création d'un véhicule

La création doit être organisée en quatre formulaires indépendants sur une seule page à défilement vertical.

Chaque formulaire doit pouvoir être complété et validé séparément.

Les quatre formulaires ne doivent pas imposer une validation simultanée.

### Formulaire 1 : informations générales

Informations de base :

- Type de véhicule.
- Marque.
- Modèle.
- Version ou finition.
- Année de fabrication.
- Année de mise en circulation.
- Couleur.
- Type de carrosserie, si applicable.
- Nombre de portes, si applicable.
- Nombre de places.
- Description commerciale.
- Mode de commercialisation : vente ou location.
- Prix de vente ou tarif de location selon le mode choisi.

Les champs doivent être adaptés au type de véhicule.

### Formulaire 2 : caractéristiques techniques

Informations possibles :

- Motorisation.
- Type de carburant ou énergie.
- Cylindrée.
- Puissance.
- Transmission.
- Boîte de vitesses.
- Type de traction.
- Nombre de cylindres.
- Consommation, si connue.
- Caractéristiques particulières.

Les champs doivent être conditionnels selon la catégorie du véhicule.

Par exemple, les caractéristiques d'une moto ne sont pas identiques à celles d'un tracteur.

### Formulaire 3 : kilométrage, état et autres informations

Informations possibles :

- Kilométrage.
- État général.
- État mécanique déclaré.
- État de la carrosserie.
- Historique d'entretien disponible.
- Documents disponibles.
- Nombre de propriétaires précédents, si connu.
- Observations complémentaires.

Pour les véhicules non routiers, les unités pertinentes doivent être utilisées.

Exemple : heures de fonctionnement pour certains tracteurs.

### Formulaire 4 : photos

Ce formulaire est consacré aux images.

Il doit permettre :

- Le chargement de plusieurs images.
- La prévisualisation.
- La suppression d'une image.
- Le remplacement d'une image.
- La sélection de l'image principale.
- La réorganisation des images.
- La vérification des formats et dimensions.

Les limites exactes du nombre d'images doivent être configurables.

## 9.4 Validation indépendante des formulaires

Chaque formulaire possède :

- Son propre état.
- Ses propres règles de validation.
- Son propre indicateur de progression.
- Sa possibilité de modification.

Exemple :

```text
GENERAL_INFORMATION       VALIDATED
TECHNICAL_INFORMATION     VALIDATED
VEHICLE_CONDITION         IN_PROGRESS
PHOTOS                    PENDING
```

La validation locale d'un formulaire signifie que les champs obligatoires sont correctement renseignés.

Elle ne signifie pas que l'annonce a été approuvée par Y-GPU.

Il faut distinguer les validations de formulaire des validations intelligentes.

## 9.5 Modification d'un véhicule

Toute modification doit produire une nouvelle version logique de l'annonce.

Les modifications sensibles déclenchent une nouvelle validation intelligente.

Les anciennes versions doivent rester traçables.

## 9.6 Statuts d'un véhicule

Prévoir notamment :

- BROUILLON.
- INCOMPLETE.
- PENDING_VALIDATION.
- VALIDATION_FAILED.
- APPROVED.
- PUBLISHED.
- RESERVED.
- SOLD.
- RENTED.
- UNAVAILABLE.
- SUSPENDED.
- ARCHIVED.

Les statuts doivent être gérés par des transitions autorisées.

# 10. GESTION DES PIÈCES DÉTACHÉES

## 10.1 Création d'un produit

Le vendeur doit pouvoir créer une fiche indépendante de ses boutiques.

La fiche contient :

- Nom de la pièce.
- Catégorie.
- Type de pièce.
- Marque.
- Description.
- Référence constructeur, si disponible.
- État : neuf ou occasion.
- Prix.
- Disponibilité.
- Quantité disponible.
- Compatibilité automobile.
- Photos.

## 10.2 Compatibilité

Le vendeur doit pouvoir renseigner les véhicules compatibles :

- Type de véhicule.
- Marque.
- Modèle.
- Année ou plage d'années.
- Motorisation, si nécessaire.
- Référence compatible.

Le système doit permettre une association à plusieurs véhicules.

## 10.3 Photos

Chaque fiche peut contenir jusqu'à cinq photos.

Le système doit permettre :

- Chargement.
- Prévisualisation.
- Suppression.
- Remplacement.
- Sélection de la photo principale.

## 10.4 Association aux boutiques

Le produit peut être lié à une ou plusieurs boutiques du vendeur.

Le système doit vérifier que la boutique appartient bien au vendeur.

## 10.5 Gestion des stocks

Chaque association produit-boutique doit permettre de définir :

- Quantité disponible.
- Prix pratiqué dans la boutique, si les tarifs peuvent différer.
- Disponibilité.
- Date de dernière mise à jour.

## 10.6 Statuts

Prévoir :

- DRAFT.
- PENDING_VALIDATION.
- APPROVED.
- PUBLISHED.
- OUT_OF_STOCK.
- UNAVAILABLE.
- SUSPENDED.
- ARCHIVED.

# 11. GESTION COMMERCIALE ET FORFAITS

## 11.1 Principes

Les concessionnaires et vendeurs de pièces détachées utilisent deux grilles commerciales distinctes.

Les deux grilles comportent six niveaux de forfait.

Les boutiques autorisées sont communes aux deux grilles.

Le système doit contrôler automatiquement les quotas avant toute publication.

## 11.2 Forfaits concessionnaires

Les unités sont :

- VTR : véhicule.
- BTQ : boutique.

| Forfait | Véhicules par boutique | Boutiques | Tarif par véhicule |
|---|---:|---:|---:|
| Classic | 2 | 1 | Gratuit |
| Extra | 10 | 2 | 1 000 F |
| Supérieur | 15 | 3 | 1 500 F |
| Premium | 20 | 5 | 2 000 F |
| Diamond | 25 | 10 | 3 000 F |
| Elite | 50 | Illimitées | 5 000 F |

Le quota de véhicules est défini par boutique.

Le forfait Classic donne accès à deux véhicules par boutique, avec une boutique gratuite.

Les montants sont exprimés en FCFA.

## 11.3 Forfaits vendeurs de pièces détachées

| Forfait | Pièces autorisées | Boutiques | Tarif par pièce |
|---|---:|---:|---:|
| Classic | 3 | 1 | 100 F |
| Extra | 15 | 2 | 125 F |
| Supérieur | 25 | 3 | 150 F |
| Premium | 40 | 5 | 200 F |
| Diamond | 60 | 10 | 250 F |
| Elite | 100 | Illimitées | 300 F |

Le nombre de boutiques autorisées est identique à celui des forfaits concessionnaires.

## 11.4 Gestion des quotas

Le système doit gérer :

- Quota maximal.
- Quota utilisé.
- Quota restant.
- Nombre de boutiques.
- Nombre de produits publiés.
- Nombre de produits en attente.
- Nombre de produits suspendus.

Les règles exactes de consommation d'un quota doivent être centralisées dans le module d'abonnement.

Il faudra notamment distinguer une annonce créée, une annonce publiée et une annonce archivée.

Le comportement de consommation du quota lors de la suppression, de l'archivage ou de la suspension devra être configurable.

## 11.5 Gestion des forfaits

Fonctionnalités :

- Consultation des forfaits.
- Souscription.
- Renouvellement.
- Changement de forfait.
- Historique des souscriptions.
- Historique des paiements.
- Gestion des échéances.
- Gestion des quotas.
- Factures et reçus.

Les conditions de durée, de renouvellement et de paiement périodique restent à formaliser.

## 11.6 Classement commercial

Le forfait donne une priorité de visibilité.

Ordre de priorité :

```text
ELITE
DIAMOND
PREMIUM
SUPERIEUR
EXTRA
CLASSIC
```

Le classement commercial ne doit jamais remplacer les filtres de pertinence.

Un véhicule qui ne correspond pas à la recherche ne doit pas être affiché simplement parce qu'il appartient à un compte Elite.

# 12. MOTEUR DE RECHERCHE

## 12.1 Principes généraux

La page d'accueil doit permettre de rechercher les principaux services de la plateforme.

Les catégories de recherche sont :

- Véhicules.
- Pièces détachées.
- Chauffeurs.
- Mécaniciens.
- Boutiques.

## 12.2 Recherche de véhicules

Filtres possibles :

- Catégorie.
- Marque.
- Modèle.
- Année.
- Prix.
- Vente ou location.
- Motorisation.
- Kilométrage.
- État.
- Localisation.
- Disponibilité.

Le système doit également accepter une recherche textuelle.

Exemple :

« Toyota Corolla automatique moins de 8 millions ».

## 12.3 Recherche de pièces détachées

Filtres :

- Nom.
- Catégorie.
- Marque.
- Modèle du véhicule compatible.
- Année.
- Référence.
- Prix.
- État.
- Disponibilité.
- Boutique.
- Localisation.

## 12.4 Recherche de chauffeurs

Filtres :

- Nom.
- Localisation.
- Expérience.
- Formation.
- Disponibilité.
- Compétences.
- Note.

## 12.5 Recherche de mécaniciens

Filtres :

- Nom.
- Localisation.
- Spécialisation.
- Expérience.
- Formation.
- Disponibilité.
- Évaluation.

## 12.6 Recherche de boutiques

La recherche doit accepter le nom de la boutique.

Elle doit également permettre de rechercher par :

- Ville.
- Quartier.
- Adresse.
- Distance.
- Type de commerce.

## 12.7 Algorithme de classement des véhicules et pièces

La priorité commerciale des forfaits est explicite.

Ordre strict :

1. Elite.
2. Diamond.
3. Premium.
4. Supérieur.
5. Extra.
6. Classic.

Processus :

```text
RECEIVE SEARCH QUERY
        |
        v
NORMALIZE SEARCH
        |
        v
APPLY RELEVANCE FILTERS
        |
        v
FILTER PUBLISHED ITEMS
        |
        v
GROUP BY PACKAGE PRIORITY
        |
        v
SORT WITHIN PACKAGE
        |
        v
RETURN PAGINATED RESULTS
```

Les critères de départage à l'intérieur d'un même forfait pourront inclure :

- Pertinence.
- Disponibilité.
- Proximité.
- Qualité des informations.
- Date de publication.

La pondération exacte doit être configurable.

Le système doit éviter qu'une annonce sans pertinence domine une recherche simplement grâce à son forfait.

# 13. PAGE D'ACCUEIL

La page d'accueil constitue le point d'entrée principal.

Elle doit permettre d'accéder rapidement aux cinq grandes catégories de recherche.

## 13.1 Sections

- En-tête.
- Logo Y-Motors.
- Connexion.
- Inscription professionnelle.
- Barre de recherche.
- Catégories principales.
- Véhicules récents.
- Véhicules populaires.
- Pièces détachées.
- Boutiques.
- Chauffeurs.
- Mécaniciens.
- Suggestions géographiques.
- Assistant conversationnel.
- Pied de page.

## 13.2 Navigation

La navigation doit rester claire sur mobile et ordinateur.

## 13.3 Résultats

Chaque résultat doit présenter :

- Photo principale.
- Nom du produit ou professionnel.
- Description courte.
- Prix, lorsqu'applicable.
- Localisation.
- Boutique.
- Disponibilité.
- Informations de confiance.
- Indicateur de visibilité commerciale.

Le classement doit être appliqué côté serveur.

Le navigateur ne doit pas décider lui-même de l'ordre commercial des résultats.

# 14. GESTION DES DISPONIBILITÉS

Chaque catégorie doit avoir une logique adaptée.

## 14.1 Véhicules à vendre

Statuts :

- Disponible.
- Réservé.
- Vendu.
- Indisponible.

## 14.2 Véhicules à louer

Prévoir :

- Calendrier.
- Date de début.
- Date de fin.
- Périodes bloquées.
- Durée minimale, si définie.
- Tarif.
- Demandes de réservation.

Les périodes réservées doivent empêcher les doubles réservations.

## 14.3 Pièces détachées

La disponibilité repose principalement sur le stock.

Informations :

- Quantité.
- Seuil d'alerte.
- Disponibilité.
- Boutique.
- Historique des mouvements.

## 14.4 Chauffeurs et mécaniciens

Chaque professionnel doit pouvoir gérer son statut :

- Disponible.
- Occupé.
- Indisponible.
- En recherche de missions.

Un calendrier pourra être utilisé pour les disponibilités détaillées.

# 15. SYSTÈME DE DEMANDES ET DE MISE EN RELATION

Y-Motors doit proposer un système de demandes de services.

Un client peut exprimer un besoin même lorsqu'il ne trouve pas immédiatement une annonce adaptée.

Exemples :

- Recherche d'une voiture à louer pendant une période.
- Recherche d'une voiture à acheter.
- Recherche d'une pièce particulière.
- Recherche d'un chauffeur.
- Recherche d'un mécanicien.

## 15.1 Cycle de vie

```text
CREATED
   |
   v
PUBLISHED
   |
   v
RESPONSES_RECEIVED
   |
   v
NEGOTIATION
   |
   v
ACCEPTED
   |
   v
COMPLETED
```

Autres états :

- CANCELLED.
- EXPIRED.
- REJECTED.

## 15.2 Réponses professionnelles

Un professionnel doit pouvoir :

- Accepter une demande.
- Refuser une demande.
- Proposer un tarif.
- Demander des informations.
- Envoyer un message.

Le client doit pouvoir consulter les réponses.

Les règles de diffusion des demandes aux professionnels doivent respecter les catégories et les zones géographiques.

# 16. MESSAGERIE INTERNE

## 16.1 Objectif

Mettre en relation les clients et les professionnels sans imposer le recours à des services externes.

## 16.2 Fonctionnalités

- Liste des conversations.
- Création d'une conversation.
- Envoi de messages.
- Réception de messages.
- Historique.
- Horodatage.
- Statut de lecture.
- Notifications.
- Archivage.
- Signalement.

## 16.3 Contexte d'une conversation

Une conversation peut être associée à :

- Un véhicule.
- Une pièce détachée.
- Une boutique.
- Un profil professionnel.
- Une demande de service.
- Une réservation.

Cela permet de conserver le contexte de la discussion.

## 16.4 Architecture

La messagerie appartient intégralement à Y-Motors.

Elle ne doit pas être hébergée ou gérée par Y-GPU.

Les messages conversationnels échangés avec l'assistant IA sont un autre mécanisme, distinct de la messagerie entre utilisateurs.

# 17. GÉOLOCALISATION

## 17.1 Données géographiques

Les boutiques et professionnels doivent pouvoir disposer de coordonnées géographiques.

Informations :

- Pays.
- Région.
- Département.
- Ville.
- Quartier.
- Adresse textuelle.
- Latitude.
- Longitude.

## 17.2 Recherche géographique

Le système doit permettre :

- Recherche par ville.
- Recherche par quartier.
- Recherche par proximité.
- Filtrage par rayon.
- Affichage cartographique.

## 17.3 Cartographie

Prévoir une intégration avec un fournisseur cartographique configurable.

Le système ne doit pas dépendre d'un fournisseur unique.

## 17.4 Confidentialité

La position exacte du domicile d'un professionnel ne doit pas être exposée automatiquement.

Pour les professionnels indépendants, la position publique doit être contrôlée par les paramètres de visibilité.

# 18. SYSTÈME DE CONFIANCE ET DE RÉPUTATION

## 18.1 Vérification des comptes

Prévoir plusieurs niveaux :

- E-mail vérifié.
- Téléphone vérifié.
- Identité vérifiée.
- Documents professionnels vérifiés.
- Boutique vérifiée.

La vérification d'un document officiel doit être distinguée d'une simple analyse de cohérence par IA.

Y-GPU ne doit pas être considéré comme une autorité administrative ou juridique.

## 18.2 Évaluations

Chaque professionnel possède des évaluations adaptées à son activité.

Concessionnaire :
- Fiabilité.
- Qualité des annonces.
- Communication.
- Respect des engagements.

Vendeur de pièces :
- Conformité.
- Disponibilité.
- Qualité du service.
- Respect des engagements.

Chauffeur :
- Ponctualité.
- Comportement.
- Conduite.
- Professionnalisme.

Mécanicien :
- Qualité du travail.
- Compétence perçue.
- Délais.
- Satisfaction.

## 18.3 Notes

Les notes doivent être calculées à partir des évaluations valides.

Prévoir :

- Note moyenne.
- Nombre d'évaluations.
- Répartition des notes.
- Commentaires.
- Date.
- Auteur.
- Contexte de la prestation.

## 18.4 Signalements

Tout utilisateur doit pouvoir signaler :

- Une annonce.
- Un profil.
- Une boutique.
- Un message.
- Un comportement.

Les signalements sont traités dans l'administration.

# 19. VALIDATION INTELLIGENTE PAR Y-GPU

## 19.1 Responsabilité

Y-GPU est chargé de l'analyse intelligente de cohérence des éléments créés ou modifiés.

Il ne décide pas des règles commerciales ou des autorisations de publication.

La décision métier finale appartient toujours à Y-Motors.

## 19.2 Éléments concernés

Les éléments susceptibles d'être soumis à validation comprennent :

- Profils.
- Profils de chauffeurs.
- Profils de mécaniciens.
- Profils de concessionnaires.
- Profils de vendeurs.
- Boutiques.
- Véhicules.
- Pièces détachées.
- Annonces.
- Images et descriptions associées.

## 19.3 Déclenchement

Toute nouvelle création ou modification d'un élément concerné déclenche un processus de validation.

Le processus doit transmettre une version complète de l'élément.

Il ne doit pas transmettre uniquement le champ modifié.

## 19.4 Contenu du paquet de validation

Le paquet doit contenir :

- Identifiant de l'élément.
- Type d'élément.
- Identifiant du propriétaire.
- Type de compte.
- Données structurées.
- Description.
- Textes associés.
- Images.
- Métadonnées des images.
- Contexte de publication.
- Version de l'élément.
- Identifiant unique de la demande.

Les fichiers images doivent être transmis sous une forme accessible au serveur Y-GPU.

Les références temporaires sécurisées peuvent être utilisées si le transfert direct des fichiers n'est pas souhaité.

## 19.5 Analyses attendues

Pour un véhicule :

- Cohérence entre catégorie et images.
- Cohérence entre marque et modèle déclarés et informations visibles.
- Cohérence entre description et photographies.
- Détection d'images manifestement sans rapport.
- Détection d'informations contradictoires.

Pour une pièce détachée :

- Cohérence entre la catégorie et les photos.
- Cohérence entre le nom et la description.
- Cohérence entre la pièce et les véhicules compatibles déclarés.
- Détection des contenus sans rapport.

Pour un profil :

- Cohérence entre les informations du profil.
- Cohérence des textes et des images.
- Détection de contenus inappropriés.
- Détection de contradictions évidentes.

L'analyse doit signaler les incohérences, pas inventer des informations manquantes.

## 19.6 Résultat de validation

Y-GPU doit renvoyer une réponse structurée contenant notamment :

```json
{
  "request_id": "unique-request-id",
  "entity_id": "entity-id",
  "entity_version": 3,
  "analysis_status": "COMPLETED",
  "coherence": "PARTIAL",
  "findings": [
    {
      "category": "IMAGE_DESCRIPTION_MISMATCH",
      "severity": "MEDIUM",
      "description": "Description et image potentiellement incohérentes"
    }
  ],
  "confidence": 0.91
}
```

Cet exemple représente un contrat indicatif, à adapter au schéma réel de Y-GPU.

Le résultat ne doit pas être interprété comme une décision de publication.

## 19.7 Décision de Y-Motors

Après réception :

1. Vérifier que la demande correspond à la bonne entité.
2. Vérifier que la version analysée est toujours la version actuelle.
3. Enregistrer le résultat.
4. Appliquer les règles métier de Y-Motors.
5. Déterminer le statut.
6. Notifier le propriétaire si nécessaire.

Si l'annonce a été modifiée pendant l'analyse, l'ancien résultat ne doit pas valider la nouvelle version.

## 19.8 États

```text
DRAFT
  |
  v
SUBMITTED
  |
  v
PENDING_GPU_VALIDATION
  |
  +------> ANALYSIS_COMPLETED
  |               |
  |               v
  |        BUSINESS_DECISION
  |               |
  |        +------+------+
  |        |             |
  |        v             v
  |     APPROVED      REJECTED
  |
  +------> GPU_UNAVAILABLE
```

Une validation humaine complémentaire doit être possible.

## 19.9 Historique

Conserver :

- Version analysée.
- Date de soumission.
- Date de traitement.
- Résultat.
- Incohérences.
- Version du modèle, si disponible.
- Décision finale de Y-Motors.
- Identité de l'administrateur intervenant, le cas échéant.

# 20. ASSISTANT CONVERSATIONNEL PAR Y-GPU

## 20.1 Responsabilité

Y-GPU héberge le modèle conversationnel.

Y-Motors fournit l'interface utilisateur et gère les interactions applicatives.

## 20.2 Interface

Créer une page de conversation accessible depuis la navigation principale.

Fonctionnalités :

- Historique des conversations.
- Création d'une conversation.
- Envoi de messages.
- Réception de réponses.
- Affichage progressif des réponses si l'API le permet.
- Gestion des erreurs.
- Possibilité de recommencer une conversation.

## 20.3 Capacités attendues

L'assistant doit pouvoir :

- Comprendre une demande imprécise.
- Clarifier les besoins.
- Poser des questions.
- Comprendre les contraintes.
- Aider à rechercher un véhicule.
- Aider à rechercher une pièce.
- Aider à trouver un chauffeur.
- Aider à trouver un mécanicien.
- Aider à comparer plusieurs offres.
- Expliquer les caractéristiques des annonces.
- Orienter l'utilisateur vers les résultats pertinents.

## 20.4 Accès aux données

L'assistant ne doit pas inventer les disponibilités, prix ou annonces.

Les données commerciales réelles doivent être récupérées par les services de Y-Motors.

Le modèle peut aider à interpréter la demande et formuler une recherche.

Y-Motors exécute la recherche et fournit les résultats réels.

## 20.5 Contexte conversationnel

Les conversations doivent être associées à un identifiant utilisateur ou à une session temporaire selon les règles de confidentialité.

Le système doit gérer :

- Identifiant de conversation.
- Historique.
- Horodatage.
- Contexte.
- Statut.
- Modèle utilisé, si disponible.

La conservation du contexte et sa durée doivent être configurables.

## 20.6 Frontière de responsabilité

Le modèle conversationnel ne doit pas :

- Modifier directement les forfaits.
- Publier des annonces sans autorisation.
- Modifier des profils sans confirmation.
- Confirmer une réservation sans validation de Y-Motors.
- Effectuer un paiement.
- Contourner les permissions.

Toute action applicative éventuelle doit passer par une opération contrôlée de Y-Motors.

# 21. NOTIFICATIONS

## 21.1 Types

Prévoir :

- Notifications internes.
- Notifications par e-mail.
- Notifications SMS si nécessaire.
- Notifications push dans une évolution mobile.

## 21.2 Événements

Exemples :

- Inscription.
- Vérification d'adresse e-mail.
- Nouvelle connexion suspecte.
- Validation d'annonce.
- Rejet d'annonce.
- Nouveau message.
- Nouvelle demande.
- Nouvelle proposition commerciale.
- Réservation.
- Annulation.
- Changement de disponibilité.
- Paiement.
- Renouvellement.
- Expiration d'un forfait.
- Évaluation reçue.
- Signalement traité.

## 21.3 Architecture

Les notifications doivent être déclenchées par des événements métier.

Le module de notification ne doit pas être responsable de la décision métier qui a généré l'événement.

Les envois doivent pouvoir être réessayés en cas d'échec.

# 22. GESTION DES RÉSERVATIONS ET TRANSACTIONS

## 22.1 Réservation

Pour les véhicules à louer, le système doit pouvoir gérer une demande de réservation.

Informations :

- Véhicule.
- Client.
- Concessionnaire.
- Boutique.
- Date de début.
- Date de fin.
- Tarif.
- Conditions.
- Statut.

## 22.2 Double réservation

Le système doit empêcher les chevauchements incompatibles.

La vérification doit être réalisée côté serveur, dans une transaction adaptée.

## 22.3 États

```text
REQUESTED
PENDING_CONFIRMATION
CONFIRMED
IN_PROGRESS
COMPLETED
CANCELLED
REJECTED
EXPIRED
```

## 22.4 Transactions

La plateforme doit être conçue pour permettre une évolution vers :

- Paiement intégré.
- Acompte.
- Paiement complet.
- Remboursement.
- Commission.
- Historique des transactions.

Le mode exact de paiement reste à définir.

La première version peut fonctionner en mise en relation sans encaissement centralisé.

# 23. FAVORIS ET COMPARAISONS

Les utilisateurs doivent pouvoir :

- Enregistrer des véhicules.
- Enregistrer des pièces.
- Suivre des boutiques.
- Enregistrer des professionnels.
- Comparer plusieurs véhicules.
- Comparer plusieurs offres.

Le système peut notifier un utilisateur lorsqu'un produit suivi change de prix ou de disponibilité.

# 24. HISTORIQUE DES VÉHICULES

Chaque véhicule peut disposer d'un historique structuré.

Informations potentielles :

- Kilométrage déclaré.
- Entretien.
- Réparations.
- Changements de propriétaire déclarés.
- Anciennes annonces.
- Documents associés.

Il faut distinguer les données déclaratives des données vérifiées.

Chaque événement doit avoir une source et une date.

# 25. DEVIS ET NÉGOCIATIONS

Un professionnel peut répondre à une demande avec une proposition tarifaire.

Une proposition contient :

- Auteur.
- Destinataire.
- Objet.
- Description.
- Montant.
- Devise.
- Durée de validité.
- Conditions.
- Statut.

Statuts :

- DRAFT.
- SENT.
- ACCEPTED.
- REJECTED.
- EXPIRED.
- CANCELLED.

Les négociations doivent conserver leur historique.

# 26. TABLEAU DE BORD DES PROFESSIONNELS

## 26.1 Tableau de bord concessionnaire

Sections :

- Vue générale.
- Profil.
- Expériences.
- Formations.
- Boutiques.
- Véhicules.
- Création de véhicule.
- Disponibilités.
- Demandes.
- Messages.
- Forfait.
- Paiements.
- Statistiques.
- Paramètres.

## 26.2 Tableau de bord vendeur de pièces

Sections :

- Vue générale.
- Profil.
- Boutiques.
- Catalogue.
- Ajouter une pièce.
- Gestion des stocks.
- Compatibilités.
- Demandes.
- Messages.
- Forfait.
- Paiements.
- Statistiques.
- Paramètres.

## 26.3 Tableau de bord chauffeur

Sections :

- Profil.
- CV.
- Expériences.
- Formations.
- Disponibilités.
- Demandes de missions.
- Messages.
- Évaluations.
- Statistiques.
- Paramètres.

## 26.4 Tableau de bord mécanicien

Sections :

- Profil.
- Compétences.
- Spécialisations.
- Expériences.
- Formations.
- Disponibilités.
- Demandes de prestations.
- Messages.
- Évaluations.
- Statistiques.
- Paramètres.

# 27. ADMINISTRATION GÉNÉRALE

## 27.1 Rôle

L'administration dispose d'une interface distincte des comptes professionnels.

## 27.2 Gestion des comptes

- Recherche.
- Consultation.
- Modification autorisée.
- Suspension.
- Réactivation.
- Vérification.
- Historique.

## 27.3 Gestion des annonces

- Liste des annonces.
- Recherche.
- Consultation.
- Historique de validation.
- Suspension.
- Suppression selon les règles.
- Traitement des signalements.

## 27.4 Gestion des boutiques

- Consultation.
- Vérification.
- Suspension.
- Modification des statuts.

## 27.5 Gestion des forfaits

- Création.
- Modification.
- Activation.
- Désactivation.
- Consultation des abonnements.
- Historique des paiements.
- Gestion des exceptions autorisées.

## 27.6 Gestion de la confiance

- Documents.
- Signalements.
- Évaluations.
- Litiges.
- Historique des décisions.

## 27.7 Gestion de Y-GPU

L'administration doit pouvoir consulter :

- Les demandes de validation.
- Les résultats.
- Les échecs techniques.
- Les traitements en attente.
- Les erreurs de communication.
- Les versions analysées.

L'administration ne doit pas accéder aux fonctions internes de Y-GPU au-delà des interfaces de supervision prévues.

## 27.8 Statistiques générales

- Nombre d'utilisateurs.
- Nombre de comptes par catégorie.
- Nombre de boutiques.
- Nombre de véhicules.
- Nombre de pièces.
- Nombre de publications.
- Nombre de demandes.
- Nombre de réservations.
- Nombre de conversations.
- Répartition géographique.
- Revenus et paiements.

# 28. STATISTIQUES ET INDICATEURS

Chaque professionnel doit disposer de statistiques adaptées à son activité.

## Concessionnaire

- Véhicules publiés.
- Véhicules consultés.
- Contacts reçus.
- Demandes de location.
- Demandes d'achat.
- Performance par boutique.

## Vendeur de pièces

- Pièces publiées.
- Pièces consultées.
- Contacts reçus.
- Produits les plus recherchés.
- Stock.
- Performance par boutique.

## Chauffeur et mécanicien

- Consultations du profil.
- Contacts reçus.
- Demandes.
- Évaluations.
- Disponibilités.

## Plateforme

- Activité quotidienne.
- Croissance.
- Répartition des utilisateurs.
- Catégories les plus consultées.
- Performance commerciale.
- Conversion des recherches en demandes.

# 29. MODÈLE CONCEPTUEL DES DONNÉES

La base de données doit être relationnelle.

PostgreSQL constitue une option recommandée, mais le choix définitif doit tenir compte de l'environnement d'hébergement.

Les entités suivantes constituent le modèle conceptuel de référence.

## 29.1 Identité

### users

- id
- email
- username
- password_hash
- role
- email_verified_at
- account_status
- created_at
- updated_at

### user_profiles

- id
- user_id
- first_name
- last_name
- profile_photo_id
- phone
- address
- city
- region
- country
- latitude
- longitude
- profile_completion
- created_at
- updated_at

### email_verification_tokens

- id
- user_id
- token_hash
- expires_at
- used_at

### user_sessions

- id
- user_id
- session_token_hash
- expires_at
- revoked_at

## 29.2 Expériences et formations

### professional_experiences

- id
- user_id
- employer_name
- employer_phone
- position
- responsible
- start_date
- end_date
- departure_reason
- description
- created_at
- updated_at

### professional_trainings

- id
- user_id
- title
- start_date
- end_date
- description
- training_level
- created_at
- updated_at

Ces deux tables doivent être utilisables par les chauffeurs, mécaniciens et concessionnaires.

## 29.3 Boutiques

### shops

- id
- owner_user_id
- name
- description
- address
- city
- region
- country
- latitude
- longitude
- phone
- opening_hours
- status
- created_at
- updated_at

## 29.4 Véhicules

### vehicles

- id
- owner_user_id
- category
- brand
- model
- version
- manufacture_year
- registration_year
- color
- technical_data
- condition_data
- description
- mileage
- operating_hours
- commercial_mode
- sale_price
- rental_price
- availability_status
- validation_status
- publication_status
- current_version
- created_at
- updated_at

Les champs techniques doivent être extensibles afin de prendre en charge les différences entre catégories.

### vehicle_shop

- id
- vehicle_id
- shop_id
- availability_status
- price_override
- created_at
- updated_at

### vehicle_images

- id
- vehicle_id
- file_id
- display_order
- is_primary
- created_at

## 29.5 Pièces détachées

### spare_parts

- id
- owner_user_id
- name
- category
- part_type
- brand
- manufacturer_reference
- description
- condition
- price
- validation_status
- publication_status
- current_version
- created_at
- updated_at

### spare_part_compatibilities

- id
- spare_part_id
- vehicle_type
- vehicle_brand
- vehicle_model
- year_from
- year_to
- engine
- reference

### spare_part_shop

- id
- spare_part_id
- shop_id
- stock_quantity
- availability_status
- price_override
- updated_at

### spare_part_images

- id
- spare_part_id
- file_id
- display_order
- is_primary

## 29.6 Abonnements

### subscription_plans

- id
- professional_type
- plan_name
- vehicle_limit_per_shop
- product_limit
- shop_limit
- price_per_item
- currency
- active

### subscriptions

- id
- user_id
- plan_id
- start_date
- end_date
- status
- created_at

### subscription_usage

- id
- subscription_id
- resource_type
- resource_id
- usage_status
- created_at

### subscription_payments

- id
- subscription_id
- amount
- currency
- payment_method
- payment_status
- transaction_reference
- created_at

Les règles exactes de facturation doivent être centralisées dans les services commerciaux.

## 29.7 Disponibilités

### availability_slots

- id
- owner_user_id
- resource_type
- resource_id
- start_at
- end_at
- availability_status

### bookings

- id
- customer_id
- provider_id
- resource_type
- resource_id
- start_at
- end_at
- amount
- currency
- booking_status
- created_at
- updated_at

## 29.8 Messagerie

### conversations

- id
- context_type
- context_id
- created_at
- updated_at

### conversation_participants

- id
- conversation_id
- user_id
- joined_at

### messages

- id
- conversation_id
- sender_id
- content
- message_type
- sent_at
- edited_at
- deleted_at

### message_reads

- id
- message_id
- user_id
- read_at

## 29.9 Demandes et devis

### service_requests

- id
- customer_id
- service_type
- description
- location
- start_at
- end_at
- budget_min
- budget_max
- status
- created_at

### service_request_responses

- id
- request_id
- provider_id
- response_text
- proposed_price
- currency
- status
- created_at

### quotations

- id
- request_id
- provider_id
- amount
- currency
- description
- valid_until
- status

## 29.10 Réputation

### reviews

- id
- author_id
- target_user_id
- service_type
- context_id
- rating
- comment
- verification_status
- created_at

### reports

- id
- reporter_id
- target_type
- target_id
- reason
- description
- status
- created_at

### verification_records

- id
- user_id
- verification_type
- document_reference
- verification_status
- reviewed_by
- reviewed_at

## 29.11 Validation Y-GPU

### validation_requests

- id
- entity_type
- entity_id
- entity_version
- request_id
- payload_reference
- status
- submitted_at
- completed_at

### validation_results

- id
- validation_request_id
- coherence_status
- findings
- confidence
- raw_result
- model_version
- created_at

### entity_versions

- id
- entity_type
- entity_id
- version_number
- snapshot_reference
- created_at
- created_by

## 29.12 Conversations IA

### ai_conversations

- id
- user_id
- session_reference
- created_at
- updated_at

### ai_messages

- id
- conversation_id
- role
- content
- created_at

## 29.13 Notifications

### notifications

- id
- user_id
- type
- title
- content
- payload
- read_at
- created_at

## 29.14 Fichiers

### media_files

- id
- owner_id
- storage_key
- original_filename
- mime_type
- size
- checksum
- created_at

Les noms de fichiers originaux ne doivent jamais servir directement de chemins de stockage.

## 29.15 Historique et audit

### audit_logs

- id
- actor_id
- action
- entity_type
- entity_id
- before_data
- after_data
- ip_address
- created_at

Le modèle physique peut être normalisé davantage pendant l'implémentation.

Les clés étrangères, index, contraintes d'unicité, règles de suppression et politiques de conservation doivent être définis explicitement.

# 30. ARCHITECTURE DES API

Les interfaces doivent être conçues autour d'une API REST versionnée.

Préfixe recommandé :

```text
/api/v1
```

## 30.1 Authentification

```text
POST /auth/register
POST /auth/verify-email
POST /auth/resend-verification
POST /auth/login
POST /auth/logout
POST /auth/refresh
POST /auth/forgot-password
POST /auth/reset-password
GET  /auth/me
```

## 30.2 Profils

```text
GET    /profiles/me
PUT    /profiles/me
GET    /profiles/{id}
PUT    /profiles/{id}
```

## 30.3 Expériences

```text
GET    /profiles/me/experiences
POST   /profiles/me/experiences
PUT    /experiences/{id}
DELETE /experiences/{id}
```

## 30.4 Formations

```text
GET    /profiles/me/trainings
POST   /profiles/me/trainings
PUT    /trainings/{id}
DELETE /trainings/{id}
```

## 30.5 Boutiques

```text
GET    /shops
POST   /shops
GET    /shops/{id}
PUT    /shops/{id}
DELETE /shops/{id}
GET    /shops/{id}/products
```

## 30.6 Véhicules

```text
GET    /vehicles
POST   /vehicles
GET    /vehicles/{id}
PUT    /vehicles/{id}
DELETE /vehicles/{id}

POST   /vehicles/{id}/sections/general
POST   /vehicles/{id}/sections/technical
POST   /vehicles/{id}/sections/condition
POST   /vehicles/{id}/images

POST   /vehicles/{id}/shops
DELETE /vehicles/{id}/shops/{shop_id}
```

## 30.7 Pièces détachées

```text
GET    /parts
POST   /parts
GET    /parts/{id}
PUT    /parts/{id}
DELETE /parts/{id}

POST   /parts/{id}/images
POST   /parts/{id}/compatibilities
POST   /parts/{id}/shops
```

## 30.8 Recherche

```text
GET /search/vehicles
GET /search/parts
GET /search/drivers
GET /search/mechanics
GET /search/shops
```

## 30.9 Disponibilités

```text
GET    /availability
POST   /availability
PUT    /availability/{id}
DELETE /availability/{id}
```

## 30.10 Réservations

```text
GET  /bookings
POST /bookings
GET  /bookings/{id}
POST /bookings/{id}/confirm
POST /bookings/{id}/reject
POST /bookings/{id}/cancel
```

## 30.11 Messagerie

```text
GET  /conversations
POST /conversations
GET  /conversations/{id}
GET  /conversations/{id}/messages
POST /conversations/{id}/messages
POST /messages/{id}/read
```

## 30.12 Forfaits

```text
GET  /subscriptions/plans
GET  /subscriptions/me
POST /subscriptions
POST /subscriptions/{id}/renew
GET  /subscriptions/{id}/usage
GET  /subscriptions/{id}/payments
```

## 30.13 Notifications

```text
GET  /notifications
POST /notifications/{id}/read
POST /notifications/read-all
```

## 30.14 Assistant

```text
POST /ai/conversations
GET  /ai/conversations
GET  /ai/conversations/{id}
POST /ai/conversations/{id}/messages
```

## 30.15 Administration

```text
GET  /admin/users
GET  /admin/vehicles
GET  /admin/parts
GET  /admin/shops
GET  /admin/validations
GET  /admin/reports
GET  /admin/statistics

POST /admin/users/{id}/suspend
POST /admin/users/{id}/activate
POST /admin/validations/{id}/review
```

Ces routes sont une proposition de contrat initial. Les méthodes et permissions exactes devront être précisées dans la documentation OpenAPI.

# 31. COMMUNICATION AVEC Y-GPU

## 31.1 Configuration

La connexion à Y-GPU doit être entièrement configurable.

Variables indicatives :

```env
YGPU_BASE_URL=http://127.0.0.1:8080/v1
YGPU_API_KEY=
YGPU_VALIDATION_TIMEOUT=
YGPU_CONVERSATION_TIMEOUT=
YGPU_ENABLED=true
```

En production, l'URL peut pointer vers l'adresse IP ou le nom d'hôte du serveur distant.

Aucune adresse réseau ne doit être codée en dur dans l'application.

## 31.2 Client interne

Créer un service dédié :

```text
YGPUClient
    |
    +-- validate_entity()
    |
    +-- create_conversation()
    |
    +-- send_conversation_message()
```

Ce client est le seul composant autorisé à gérer les communications applicatives avec Y-GPU.

Il doit gérer :

- Authentification.
- Sérialisation.
- Transfert des fichiers ou références.
- Délais d'attente.
- Gestion des erreurs.
- Journalisation.
- Corrélation des requêtes.

## 31.3 Validation

Exemple de contrat conceptuel :

```http
POST /validation/requests
```

```json
{
  "request_id": "uuid",
  "entity": {
    "type": "vehicle",
    "id": "vehicle-id",
    "version": 2,
    "owner_type": "dealer",
    "data": {
      "brand": "Toyota",
      "model": "Corolla",
      "year": 2020,
      "description": "Véhicule à vendre"
    },
    "images": [
      {
        "reference": "secure-image-reference"
      }
    ]
  },
  "context": {
    "operation": "CREATE",
    "category": "VEHICLE_LISTING"
  }
}
```

Ce format est indicatif. Le contrat réel devra être aligné sur l'API de Y-GPU.

La transmission doit contenir toutes les données nécessaires à l'analyse de l'élément concerné.

## 31.4 Réponse

Le résultat doit être corrélé avec :

- request_id.
- entity_id.
- entity_version.

Y-Motors ne doit jamais appliquer un résultat à un autre élément ou à une version différente.

## 31.5 Gestion asynchrone

Le traitement de validation doit être asynchrone lorsque son temps d'exécution le justifie.

Prévoir :

- File de traitement.
- Worker.
- Retry.
- Backoff.
- Timeout.
- Dead-letter queue.
- Suivi du statut.
- Reprise après redémarrage.

## 31.6 Idempotence

Une même demande ne doit pas provoquer plusieurs validations métier contradictoires.

Utiliser un identifiant unique de demande et un mécanisme d'idempotence.

## 31.7 Conversation

Le service de conversation doit utiliser l'interface réellement exposée par Y-GPU.

Le contrat doit permettre de transmettre :

- Identifiant de conversation.
- Identifiant utilisateur ou session.
- Message.
- Historique nécessaire.
- Contexte autorisé.

La structure exacte dépendra de l'API conversationnelle de Y-GPU.

**Ne pas supposer que l'API de validation et l'API de conversation utilisent les mêmes routes.**

# 32. SÉCURITÉ ET PROTECTION DES DONNÉES

## 32.1 Authentification

- Hashage sécurisé des mots de passe.
- Protection contre les attaques par force brute.
- Limitation des tentatives.
- Protection des sessions.
- Expiration.
- Révocation.

## 32.2 Autorisations

Mettre en place un système RBAC.

Chaque rôle possède des permissions explicites.

Un concessionnaire ne peut pas modifier les données d'un autre concessionnaire.

Un vendeur ne peut pas modifier les produits d'une boutique qui ne lui appartient pas.

Un chauffeur ne peut pas modifier un autre profil.

Les administrateurs disposent de permissions séparées et traçables.

## 32.3 Protection des fichiers

- Vérification du MIME type.
- Vérification de la taille.
- Limitation des extensions.
- Renommage des fichiers.
- Stockage sécurisé.
- Protection contre les fichiers malveillants.
- Contrôle des accès.
- URLs temporaires pour les contenus privés.

## 32.4 API

- HTTPS en production.
- Authentification.
- Autorisations.
- Rate limiting.
- Validation des entrées.
- Protection contre les injections.
- CORS contrôlé.
- Journalisation.

## 32.5 Données personnelles

Les informations personnelles doivent être protégées.

Les numéros de téléphone et adresses privées ne doivent pas être rendus publics automatiquement.

Prévoir les mécanismes de consultation, modification, export et suppression des données conformément aux règles applicables.

## 32.6 Y-GPU

Les échanges avec Y-GPU doivent être authentifiés.

Les fichiers transmis doivent être accessibles uniquement pendant la durée nécessaire.

Les secrets ne doivent jamais être exposés dans le navigateur.

Les résultats de validation doivent être protégés contre les modifications non autorisées.

# 33. GESTION DES ERREURS ET RÉSILIENCE

Le système doit prévoir les situations suivantes :

- Perte de connexion à la base de données.
- Indisponibilité de Y-GPU.
- Échec de transfert d'image.
- Échec d'envoi d'e-mail.
- Échec d'une notification.
- Échec de paiement.
- Échec de validation.
- Interruption pendant une réservation.

Chaque erreur doit être identifiable et journalisée.

Les traitements qui peuvent être repris doivent être idempotents.

Une erreur technique ne doit pas être confondue avec un rejet métier.

Exemple :

```text
VALIDATION_REJECTED
```

n'est pas équivalent à :

```text
VALIDATION_SERVICE_UNAVAILABLE
```

Cette distinction est obligatoire.

# 34. ARCHITECTURE DE DÉPLOIEMENT

## 34.1 Séparation des serveurs

L'application Y-Motors et Y-GPU sont déployés indépendamment.

Architecture indicative :

```text
                INTERNET
                   |
                   v
             Y-MOTORS VPS
                   |
       +-----------+-----------+
       |           |           |
      WEB         API       DATABASE
       |           |           |
       +-----------+-----------+
                   |
              NETWORK API
                   |
                   v
                Y-GPU
                   |
          +--------+--------+
          |                 |
      VALIDATION       CONVERSATION
          |                 |
          +--------+--------+
                   |
                GPU HOST
```

## 34.2 Serveur Y-Motors

Il héberge :

- Application web.
- Backend.
- Base de données.
- Stockage ou accès au stockage.
- Workers.
- Messagerie.
- Notifications.
- Administration.

## 34.3 Serveur Y-GPU

Il héberge les services intelligents partagés.

Il doit être indépendant de Y-Motors.

Une interruption du serveur GPU ne doit pas entraîner l'arrêt du serveur web.

## 34.4 Environnements

Prévoir :

- Development.
- Testing.
- Staging.
- Production.

Les configurations et secrets doivent être différents.

## 34.5 Conteneurisation

Docker et Docker Compose peuvent être utilisés pour faciliter le déploiement.

Les services doivent être isolés.

Les volumes persistants doivent être prévus pour les données nécessaires.

## 34.6 Sauvegardes

Prévoir :

- Sauvegarde régulière de la base.
- Sauvegarde des fichiers.
- Sauvegarde de la configuration.
- Test périodique de restauration.
- Politique de rétention.

# 35. PERFORMANCES ET ÉVOLUTIVITÉ

## 35.1 Pagination

Les listes doivent être paginées.

Ne jamais charger tous les véhicules ou toutes les pièces en une seule requête.

## 35.2 Indexation

Prévoir des index sur :

- Identifiants.
- Marques.
- Modèles.
- Catégories.
- Prix.
- Statuts.
- Dates.
- Coordonnées géographiques.
- Identifiants de boutiques.
- Identifiants de propriétaires.

## 35.3 Cache

Les données fréquemment consultées peuvent être mises en cache :

- Catégories.
- Marques.
- Modèles.
- Forfaits.
- Paramètres publics.
- Résultats de recherche adaptés.

Les données de disponibilité doivent avoir une stratégie de fraîcheur adaptée.

## 35.4 Traitements asynchrones

Utiliser des workers pour :

- Validation Y-GPU.
- Envoi d'e-mails.
- Notifications.
- Traitement d'images.
- Génération de documents.
- Agrégation statistique.

## 35.5 Évolutivité

L'architecture doit pouvoir évoluer vers :

- Une application mobile.
- Plusieurs serveurs applicatifs.
- Plusieurs workers.
- Un moteur de recherche spécialisé.
- Une architecture de services distribués si le besoin le justifie.

Il n'est pas nécessaire de commencer avec des microservices.

Un monolithe modulaire bien structuré est une excellente base.

# 36. TESTS ET VALIDATION

## 36.1 Tests unitaires

Tester chaque service indépendamment.

Exemples :

- Inscription.
- Authentification.
- Vérification e-mail.
- Calcul des quotas.
- Gestion des boutiques.
- Association produit-boutique.
- Gestion des disponibilités.
- Classement des annonces.
- Validation des permissions.

## 36.2 Tests d'intégration

Tester les interactions :

- API et base de données.
- Messagerie et notifications.
- Y-Motors et Y-GPU.
- Gestion des abonnements.
- Gestion des fichiers.
- Réservations.

## 36.3 Tests fonctionnels

Scénarios obligatoires :

1. Inscription d'un concessionnaire.
2. Vérification de son e-mail.
3. Complément du profil.
4. Création d'une boutique.
5. Création d'un véhicule.
6. Validation des quatre formulaires.
7. Transmission à Y-GPU.
8. Réception du résultat.
9. Publication selon les règles de Y-Motors.
10. Consultation publique.

Répéter un parcours équivalent pour un vendeur de pièces détachées.

Tester également :

- Création d'un CV chauffeur.
- Création d'un profil mécanicien.
- Recherche publique.
- Messagerie.
- Disponibilités.
- Réservations.
- Gestion des forfaits.
- Administration.

## 36.4 Tests de sécurité

- Tentative d'accès à une boutique étrangère.
- Modification d'un produit appartenant à un autre compte.
- Accès à une conversation non autorisée.
- Tentative de falsification d'un résultat de validation.
- Réutilisation d'un jeton expiré.
- Tentative de dépassement de quota.

## 36.5 Tests de charge

Tester notamment :

- Recherche simultanée.
- Consultation des annonces.
- Chargement d'images.
- Messagerie concurrente.
- Publications simultanées.
- File de validation.
- Indisponibilité de Y-GPU.

# 37. PHASAGE DE DÉVELOPPEMENT

Le développement doit être organisé en phases cohérentes.

## Phase 1 — Fondations

- Architecture.
- Base de données.
- Authentification.
- Vérification e-mail.
- Gestion des rôles.
- Profils.
- Gestion des fichiers.

## Phase 2 — Profils professionnels

- Chauffeurs.
- Mécaniciens.
- Expériences.
- Formations.
- CV dynamique.
- Profils concessionnaires.
- Profils vendeurs.

## Phase 3 — Boutiques et produits

- Création des boutiques.
- Gestion des boutiques.
- Véhicules.
- Pièces détachées.
- Images.
- Associations produit-boutique.
- Gestion des statuts.

## Phase 4 — Commercialisation

- Forfaits.
- Abonnements.
- Quotas.
- Facturation.
- Paiements selon le mode retenu.

## Phase 5 — Recherche publique

- Page d'accueil.
- Catalogue.
- Filtres.
- Classement par forfait.
- Recherche géographique.
- Pages publiques.

## Phase 6 — Interactions

- Messagerie.
- Demandes.
- Devis.
- Disponibilités.
- Réservations.

## Phase 7 — Confiance

- Vérifications.
- Évaluations.
- Signalements.
- Administration.

## Phase 8 — Intégration Y-GPU

- Client API.
- Validation des profils.
- Validation des véhicules.
- Validation des pièces.
- Gestion des versions.
- Assistant conversationnel.
- Historique des traitements.

## Phase 9 — Intelligence commerciale

- Statistiques.
- Favoris.
- Comparaisons.
- Historique des véhicules.
- Recommandations.
- Recherche conversationnelle avancée.

## Phase 10 — Production

- Tests.
- Optimisation.
- Sécurité.
- Déploiement.
- Sauvegardes.
- Supervision.
- Documentation opérationnelle.

# 38. CRITÈRES D'ACCEPTATION

Le projet ne doit pas être considéré comme fonctionnel tant que les parcours suivants ne sont pas opérationnels.

### Parcours concessionnaire

- Inscription.
- Vérification de l'e-mail.
- Complément du profil.
- Ajout d'expériences.
- Ajout de formations.
- Création de plusieurs boutiques selon le forfait.
- Création d'un véhicule.
- Validation indépendante des formulaires.
- Association à une ou plusieurs boutiques.
- Transmission à Y-GPU.
- Publication après décision de Y-Motors.
- Gestion des disponibilités.
- Consultation des statistiques.

### Parcours vendeur de pièces

- Inscription.
- Vérification.
- Complément du profil.
- Création des boutiques.
- Création des pièces.
- Ajout de cinq photos maximum.
- Définition des compatibilités.
- Association aux boutiques.
- Gestion du stock.
- Validation par Y-GPU.
- Publication.
- Gestion des quotas.

### Parcours chauffeur

- Inscription.
- Vérification.
- Profil.
- Expériences.
- Formations.
- CV dynamique.
- Disponibilités.
- Évaluations.
- Demandes de missions.

### Parcours mécanicien

- Inscription.
- Vérification.
- Profil.
- Expériences.
- Formations.
- Compétences.
- Disponibilités.
- Évaluations.
- Demandes de prestations.

### Parcours client

- Arrivée sur la page d'accueil.
- Recherche d'un véhicule.
- Recherche d'une pièce.
- Recherche d'une boutique.
- Recherche d'un chauffeur.
- Recherche d'un mécanicien.
- Consultation d'une fiche.
- Contact d'un professionnel.
- Messagerie.
- Demande de service.
- Réservation lorsque disponible.
- Évaluation après prestation.

### Parcours intelligent

- Création d'un élément.
- Transmission complète à Y-GPU.
- Analyse.
- Réception du résultat.
- Vérification de la version.
- Décision de Y-Motors.
- Historisation.
- Notification.

### Parcours administratif

- Connexion administrateur.
- Gestion des utilisateurs.
- Gestion des annonces.
- Gestion des boutiques.
- Gestion des forfaits.
- Gestion des signalements.
- Supervision des validations.
- Consultation des statistiques.

# 39. DÉCISIONS RESTANT À FORMALISER

Les éléments suivants ne doivent pas être inventés par l'implémenteur.

Ils devront être définis avant ou pendant les phases correspondantes.

## 39.1 Comptes clients

- Un visiteur peut-il contacter un professionnel sans compte ?
- Faut-il un compte client pour envoyer des messages ?
- Quelles données sont obligatoires pour un client ?

## 39.2 Forfaits

- Durée des forfaits.
- Paiement unique ou périodique.
- Mode de facturation exact par véhicule.
- Moment où le quota est consommé.
- Règle de libération d'un emplacement.
- Gestion des changements de forfait.
- Gestion des dépassements.
- Conditions d'expiration.

## 39.3 Paiements

- Paiement direct ou centralisé.
- Fournisseurs de paiement.
- Commissions.
- Remboursements.
- Acomptes.
- Gestion des litiges.

## 39.4 Location

- Confirmation automatique ou manuelle.
- Dépôt de garantie.
- Conditions d'annulation.
- Assurance.
- Documents nécessaires.
- Gestion des retards.

## 39.5 Modération

- Seuils de confiance.
- Niveaux de sévérité.
- Cas de rejet automatique.
- Cas de validation humaine obligatoire.
- Délai maximal de traitement.

## 39.6 Recherche

- Règles de départage au sein d'un même forfait.
- Importance de la proximité.
- Importance de la réputation.
- Gestion des annonces sponsorisées éventuelles.

## 39.7 Technologies

- Framework frontend.
- Framework backend.
- Système de stockage.
- Fournisseur cartographique.
- Fournisseur d'e-mails.
- Technologie de messagerie temps réel.
- Fournisseur de paiement.

Les choix doivent être documentés dans un ADR (Architecture Decision Record) lorsqu'ils ont un impact structurant.

---

# 40. DIRECTIVES À L'IMPLÉMENTEUR IA

Cette section est particulièrement importante.

Le présent README est le document de référence fonctionnel et architectural de Y-Motors.

L'implémenteur doit respecter les directives suivantes.

## 40.1 Ne pas réduire le périmètre

Ne pas transformer le projet en simple catalogue de véhicules.

Les quatre catégories professionnelles et les cinq domaines de recherche doivent être préservés.

## 40.2 Ne pas mélanger les responsabilités

Y-Motors gère toute la logique métier applicative.

Y-GPU fournit exclusivement :

- Validation intelligente.
- Conversations intelligentes.

Ne pas déplacer les règles commerciales vers Y-GPU.

## 40.3 Respecter les forfaits

Les six niveaux commerciaux et leurs quotas doivent être implémentés conformément aux grilles définies.

Ne pas inventer de prix ou de quotas.

## 40.4 Respecter la relation boutique-produit

La création d'une boutique et celle d'un produit sont indépendantes.

Un produit peut être lié à une ou plusieurs boutiques.

Ne pas dupliquer automatiquement un produit pour chaque boutique.

## 40.5 Respecter les quatre formulaires des véhicules

Les formulaires doivent être indépendants, accessibles sur une même page à défilement vertical.

Leur validation locale ne doit pas être confondue avec la validation intelligente.

## 40.6 Respecter la version des éléments

Toute modification d'un élément soumis à validation doit produire une nouvelle version.

Un résultat de validation ancien ne peut pas approuver une nouvelle version.

## 40.7 Ne pas inventer les règles manquantes

Lorsqu'une règle n'est pas définie :

1. Identifier le besoin.
2. Identifier les conséquences.
3. Proposer une décision.
4. Documenter cette décision.
5. Attendre son approbation si elle modifie une règle commerciale ou fonctionnelle importante.

## 40.8 Construire progressivement

Ne pas générer l'ensemble de l'application en un seul bloc de code.

Procéder module par module.

Pour chaque module :

1. Définir son périmètre.
2. Définir ses données.
3. Définir ses interfaces.
4. Implémenter les services.
5. Implémenter les API.
6. Implémenter l'interface.
7. Ajouter les tests.
8. Documenter.
9. Valider avant de passer au module suivant.

## 40.9 Maintenir une documentation technique

Le projet doit contenir au minimum :

```text
docs/
    architecture/
    database/
    api/
    business-rules/
    integrations/
    deployment/
    security/
    decisions/
```

Prévoir également :

- README.md.
- .env.example.
- Documentation d'installation.
- Documentation de déploiement.
- Documentation API.
- Migrations de base de données.
- Tests automatisés.

## 40.10 Préserver la maintenabilité

Le code doit être :

- Modulaire.
- Typé lorsque la technologie le permet.
- Documenté.
- Testable.
- Sécurisé.
- Réutilisable.
- Extensible.

Éviter les dépendances circulaires et les règles métier dispersées dans les composants graphiques.

# 41. CONCLUSION

Y-Motors doit devenir une plateforme automobile complète, structurée autour de quatre catégories de professionnels et de cinq grandes familles de services.

Son architecture doit permettre de faire cohabiter :

- Une marketplace de véhicules.
- Une marketplace de pièces détachées.
- Un annuaire de chauffeurs.
- Un annuaire de mécaniciens.
- Un réseau de boutiques.
- Un système de mise en relation.
- Une messagerie.
- Des réservations et disponibilités.
- Des forfaits commerciaux.
- Un système de confiance.
- Une administration centralisée.
- Une validation multimodale.
- Un assistant conversationnel.

La distinction entre Y-Motors et Y-GPU est fondamentale.

Y-Motors conserve la maîtrise de ses utilisateurs, de ses données, de ses règles commerciales, de ses opérations et de son fonctionnement.

Y-GPU intervient comme service externe spécialisé dans l'analyse de cohérence et la conversation.

Cette architecture doit permettre à Y-Motors de fonctionner de manière autonome, tout en bénéficiant de capacités intelligentes hébergées indépendamment.

**Objectif final : construire une plateforme automobile robuste, évolutive, commercialement viable et techniquement indépendante de son infrastructure IA.**

---

**FIN DU CAHIER DES CHARGES Y-MOTORS — VERSION 1.0**

# Annexe — Pile de données et préparation de la version 2

*Ajoutée le 2026-12-06. Décision du propriétaire. Règles communes : `readme_cons.md` §35.*

## Trois systèmes de données, propres à Y-Motors

La pile Docker de Y-Motors a **ses propres** instances. Aucune base n'est partagée avec un autre projet.

- **PostgreSQL** : la source de vérité, avec une base séparée pour la comptabilité. Toute écriture métier commence ici.
- **SeaweedFS**, bucket `ymotors-files` : tous les fichiers (photos des véhicules, des pièces et des boutiques, documents de vérification, fichiers des conversations). Ce stockage est toujours actif (`YM_STORAGE_BACKEND=s3` par défaut). Les fichiers sont servis par l'application après contrôle d'accès. Y-GPU les lit par un lien signé qui expire après 15 minutes (`/media/t`). À l'initialisation, les fichiers de l'ancien stockage local sont repris dans le bucket sans rien écraser.
- **ArangoDB**, base `ymotors` : les **relations entre entités**. C'est une projection de PostgreSQL, réconciliée par le worker toutes les `GRAPH_SYNC_SECONDS` (300 s par défaut) et reconstructible à tout moment. Une panne d'ArangoDB ne bloque aucune opération.

Identifiants dans `.env` (générés par `socle/integrate_datastack.py`, mode 600) : `YM_SEAWEED_ACCESS_KEY`, `YM_SEAWEED_SECRET_KEY`, `YM_ARANGO_PASSWORD`. La configuration S3 de SeaweedFS (`seaweedfs-s3.local.json`) est générée et n'est pas versionnée. Les sauvegardes chiffrées comprennent PostgreSQL, le bucket et l'export JSONL du graphe.

## Graphe des relations (`services/graph.py`, graphe `ymotors`)

Le graphe ne contient aucune donnée personnelle : ni e-mail, ni téléphone, ni nom de personne, ni adresse, ni coordonnées, ni montant de paiement. Le test `tests/test_graph.py` le vérifie.

Sommets :

| Collection | Table source | Attributs copiés |
|---|---|---|
| `users` | `User` | role, state |
| `shops` | `Shop` | kind, slug, name, city, region, status |
| `vehicles` | `Vehicle` | category, brand, model, manufacture_year, commercial_mode, status |
| `parts` | `Part` | name, category, brand, status |
| `service_requests` | `ServiceRequest` | number, service_type, city, status |
| `quotations` | `Quotation` | number, status |
| `bookings` | `Booking` | number, resource_type, status |
| `subscriptions` | `Subscription` | status, start_date, end_date |

Arêtes :

| Relation | Sens | Source (clé → clé) |
|---|---|---|
| `owns_shop` | `users` → `shops` | `Shop` (owner_user_id → id) |
| `owns_vehicle` | `users` → `vehicles` | `Vehicle` (owner_user_id → id) |
| `owns_part` | `users` → `parts` | `Part` (owner_user_id → id) |
| `vehicle_in_shop` | `vehicles` → `shops` | `VehicleShop` (vehicle_id → shop_id) |
| `part_in_shop` | `parts` → `shops` | `PartShop` (part_id → shop_id) |
| `requested` | `users` → `service_requests` | `ServiceRequest` (customer_id → id) |
| `accepted_by` | `service_requests` → `users` | `ServiceRequest` (id → accepted_provider_id) |
| `responds` | `users` → `service_requests` | `ServiceResponse` (provider_id → request_id) |
| `quotes` | `quotations` → `service_requests` | `Quotation` (id → request_id) |
| `quoted_by` | `quotations` → `users` | `Quotation` (id → provider_id) |
| `books` | `users` → `bookings` | `Booking` (customer_id → id) |
| `booked_with` | `bookings` → `users` | `Booking` (id → provider_id) |
| `booked_at` | `bookings` → `shops` | `Booking` (id → shop_id) |
| `reviews` | `users` → `users` | `Review` (author_id → target_user_id) |
| `subscribed` | `users` → `subscriptions` | `Subscription` (user_id → id) |

Lecture des relations : `graph.neighbors("<collection>", "<id>", depth)`.

## Version 2 : architecture hexagonale

La version 2 réorganisera Y-Motors en ports et adaptateurs, selon la cible commune de `readme_cons.md` §35.4 :
- `domain/` : règles métier en Python pur ;
- `application/` : cas d'usage ;
- `ports/` : interfaces ;
- `adapters/` : PostgreSQL, SeaweedFS, ArangoDB, Y-GPU, paiements, e-mail, comptabilité, web.

Pour la migration :
- le module de stockage actuel devient l'adaptateur SeaweedFS du port `FileStore` ;
- `services/graph.py` devient la déclaration du graphe côté domaine et l'adaptateur ArangoDB du port `RelationGraph` ;
- les modules `services/*.py` se répartissent entre `domain/` et `application/` ;
- les tests actuels restent le filet de sécurité de la migration.

La pile de données ne change pas.
