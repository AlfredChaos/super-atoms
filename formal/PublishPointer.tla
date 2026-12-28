------------------------------ MODULE PublishPointer ------------------------------
(*
  Model: published pointer, slug lock and restore interaction.

  Implementation mapped to this model:
  - app/domain/publishing.py
      publish_project   -> Publish. Locks the project row, requires a verified
                           version whose pages contain the entry route. The
                           slug is chosen before first publish and locked after
                           (projects.published_at is never cleared).
      unpublish_project -> Unpublish. Clears published_version_id, keeps slug
                           and published_at, idempotent.
  - app/domain/versions.py
      restore_version   -> Restore. Creates a new verified version from a
                           verified version, moves head (default branch), and
                           never touches projects.published_version_id.

  Abstracted away:
  - pages/entry-route validation, artifact copying, canvas and events
  - at most three versions are modelled (Versions); a version is either absent,
    draft (never publishable/restorable) or verified
  - one project; slug is one of two candidate values

  Ghost variables lastAction and publishedBefore record what the previous
  action touched, so TLC can check that Restore leaves published unchanged and
  that Publish/Unpublish are the only actions that change it.
*)

EXTENDS Naturals, TLC

Versions == {"v1", "v2", "v3"}
VersionStates == {"absent", "draft", "verified"}
Slugs == {"s1", "s2"}
NoSlug == "none"
NoVersion == "none"

VARIABLES
  versionState,       \* function Versions -> VersionStates
  head,               \* NoVersion or a verified version
  published,          \* NoVersion or a verified version
  publishedAt,        \* BOOLEAN: projects.published_at is set (monotonic)
  slug,               \* NoSlug or an allocated slug
  firstSlug,          \* ghost: slug at first publish
  lastAction,         \* ghost: action that produced this state
  publishedBefore     \* ghost: published pointer before that action

vars == <<versionState, head, published, publishedAt, slug, firstSlug,
         lastAction, publishedBefore>>

Init ==
  /\ versionState = [v \in Versions |-> "absent"]
  /\ head = NoVersion
  /\ published = NoVersion
  /\ publishedAt = FALSE
  /\ slug = NoSlug
  /\ firstSlug = NoSlug
  /\ lastAction = "init"
  /\ publishedBefore = NoVersion

CreateVerified(v) ==
  /\ versionState[v] = "absent"
  /\ versionState' = [versionState EXCEPT ![v] = "verified"]
  /\ lastAction' = "create"
  /\ publishedBefore' = published
  /\ UNCHANGED <<head, published, publishedAt, slug, firstSlug>>

CreateDraft(v) ==
  /\ versionState[v] = "absent"
  /\ versionState' = [versionState EXCEPT ![v] = "draft"]
  /\ lastAction' = "create"
  /\ publishedBefore' = published
  /\ UNCHANGED <<head, published, publishedAt, slug, firstSlug>>

(* Moving head to a verified version (generation or conversation switch). *)
MoveHead(v) ==
  /\ versionState[v] = "verified"
  /\ head' = v
  /\ lastAction' = "head"
  /\ publishedBefore' = published
  /\ UNCHANGED <<versionState, published, publishedAt, slug, firstSlug>>

(* Publish requires a verified version. Slug may change only before first
   publish; after that the requested slug must equal the locked slug. *)
Publish(v, s) ==
  /\ versionState[v] = "verified"
  /\ (publishedAt => s = slug)
  /\ s \in Slugs
  /\ published' = v
  /\ publishedAt' = TRUE
  /\ slug' = s
  /\ firstSlug' = IF publishedAt THEN firstSlug ELSE s
  /\ lastAction' = "publish"
  /\ publishedBefore' = published
  /\ UNCHANGED <<versionState, head>>

Unpublish ==
  /\ published # NoVersion
  /\ published' = NoVersion
  /\ lastAction' = "unpublish"
  /\ publishedBefore' = published
  /\ UNCHANGED <<versionState, head, publishedAt, slug, firstSlug>>

(* Restore copies a verified version into a new verified slot, moves head and
   must leave published, publishedAt, slug untouched. *)
Restore(src, dst) ==
  /\ versionState[src] = "verified"
  /\ versionState[dst] = "absent"
  /\ versionState' = [versionState EXCEPT ![dst] = "verified"]
  /\ head' = dst
  /\ lastAction' = "restore"
  /\ publishedBefore' = published
  /\ UNCHANGED <<published, publishedAt, slug, firstSlug>>

Next ==
  \/ \E v \in Versions : CreateVerified(v)
  \/ \E v \in Versions : CreateDraft(v)
  \/ \E v \in Versions : MoveHead(v)
  \/ \E v \in Versions, s \in Slugs : Publish(v, s)
  \/ Unpublish
  \/ \E src, dst \in Versions : Restore(src, dst)
  \/ UNCHANGED vars

Spec ==
  /\ Init
  /\ [][Next]_vars
  /\ WF_vars(Unpublish)

--------------------------------------------------------------------------------
(* Safety invariants *)

TypeOK ==
  /\ versionState \in [Versions -> VersionStates]
  /\ head \in Versions \cup {NoVersion}
  /\ published \in Versions \cup {NoVersion}
  /\ publishedAt \in BOOLEAN
  /\ slug \in Slugs \cup {NoSlug}
  /\ firstSlug \in Slugs \cup {NoSlug}
  /\ lastAction \in {"init", "create", "head", "publish", "unpublish", "restore"}
  /\ publishedBefore \in Versions \cup {NoVersion}

(* Only verified versions can be head or live. *)
PointersVerified ==
  /\ (head # NoVersion) => versionState[head] = "verified"
  /\ (published # NoVersion) => versionState[published] = "verified"

(* After the first publish the slug is locked forever, including after
   unpublish (published_at is never cleared). *)
SlugLockedAfterPublish ==
  publishedAt => (slug = firstSlug /\ slug # NoSlug)

(* published_at is only ever set to TRUE, never cleared. *)
PublishedAtSticky ==
  publishedAt = (firstSlug # NoSlug)

(* Audit fields survive unpublish: an offline project keeps its slug. *)
UnpublishKeepsSlug ==
  (published = NoVersion /\ publishedAt) => slug # NoSlug

(* Restore must never change the published pointer. *)
RestoreKeepsPublished ==
  lastAction = "restore" => published = publishedBefore

(* Only publish/unpublish may change the published pointer. *)
OnlyPublishChangesPointer ==
  lastAction \in {"init", "create", "head", "restore"}
    => published = publishedBefore

(* Liveness: a live app can always be taken offline. *)
CanUnpublish ==
  (published # NoVersion) ~> (published = NoVersion)

================================================================================
