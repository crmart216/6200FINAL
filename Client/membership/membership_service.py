"""Publish signed roster updates and apply the durable membership inbox."""

from dataclasses import replace
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from Security.models.group_models.group_state import GroupState
from Security.services.group_services.group_service import GroupService
from Security.services.group_services.key_services.key_package_service import KeyPackageService, TrustedIdentity

from ..networking.api_client import ApiClient, ApiClientError
from .membership_codec import decode_state, encode_state, roster_context, welcome_context
from ..models.groups.local_group import LocalGroup
from ..models.accounts.local_identity import LocalIdentity
from ..models.groups.membership import (
    AppliedMembership, LeafRoster, MembershipArtifact, MembershipDelivery, MembershipPublication,
    MembershipSyncResult, StagedMembership,
)
from ..storage.state_store import ClientStateStore


class MembershipService:
    def __init__(self, store: ClientStateStore, api: ApiClient, groups: GroupService, packages: KeyPackageService) -> None:
        self._store: ClientStateStore = store
        self._api: ApiClient = api
        self._groups: GroupService = groups
        self._packages: KeyPackageService = packages

    @staticmethod
    def _signer(identity: LocalIdentity) -> Ed25519PrivateKey:
        return Ed25519PrivateKey.from_private_bytes(identity.signing_private_key)

    def load(self, identity: LocalIdentity, group_id: str) -> tuple[LocalGroup, GroupState, LeafRoster]:
        group = self._store.load_group(group_id)
        if group is None or group.status != "confirmed":
            raise ValueError("The group has no applied local state.")
        applied = self._store.load_membership(group_id)
        if applied is not None and not applied.active:
            raise ValueError("You are no longer a member of this group.")
        state, roster = decode_state(group.snapshot)
        expected = (applied.epoch, applied.roster) if applied is not None else (0, (group.summary.founder_id,))
        if (
            (state.epoch, roster) != expected or state.member_id != identity.profile.id
            or (state.group_id, state.title, roster[0]) != (group_id, group.summary.name, group.summary.founder_id)
        ):
            raise ValueError("The saved membership does not match this account or group.")
        return group, state, roster

    def complete_join(self, identity: LocalIdentity, token: str, invitation_id: UUID) -> None:
        invitation = self._api.get_invitation(token, invitation_id)
        if invitation.invitation_id != invitation_id or invitation.inviter_user_id != identity.profile.id:
            raise ValueError("Select one of your outgoing invitations.")
        group, state, roster = self.load(identity, invitation.group_id)
        staged = self._store.load_staged_membership(group.summary.id)
        if staged is not None:
            if staged.publication.invitation_id != invitation_id:
                raise ValueError("Sync the existing membership operation first.")
            self._publish(identity, token, staged)
            return
        recipient = invitation.invitee_user_id
        if invitation.status == "completed" and recipient in roster:
            return
        if invitation.group_name != group.summary.name or invitation.status not in ("accepted", "claimed"):
            raise ValueError("The invitation is not ready to complete.")
        if recipient in roster or group.summary.founder_id != identity.profile.id:
            raise ValueError("Only the founder can add a new member.")
        public = self._api.claim_invitation(token, invitation_id)
        directory = self._directory(token)
        if not self._packages.verify_package(public, TrustedIdentity(recipient.encode(), directory[recipient])):
            raise ValueError("The approved package does not match the invitee's directory identity.")
        updated = replace(state, epoch=state.epoch + 1)
        next_roster = (*roster, recipient)
        signer = self._signer(identity)
        encrypted = self._groups.seal_welcome(updated.cipher, signer, public, welcome_context(
            group.summary, updated.epoch, next_roster, invitation_id, recipient, public.package_id,
        ))
        commit = signer.sign(roster_context(group.summary, updated.epoch, next_roster, invitation_id))
        deliveries = [MembershipArtifact(uuid4(), recipient, "welcome", encrypted)]
        deliveries.extend(MembershipArtifact(uuid4(), peer, "commit", commit)
                          for peer in roster if peer is not None and peer != identity.profile.id)
        publication = MembershipPublication(state.group_id, updated.epoch, next_roster, invitation_id, tuple(deliveries))
        self._stage_and_publish(identity, token, publication, updated)

    def remove_member(self, identity: LocalIdentity, token: str, group_id: str, user_id: str) -> None:
        group, state, roster = self.load(identity, group_id)
        if group.summary.founder_id != identity.profile.id or user_id == identity.profile.id:
            raise ValueError("Only the founder can remove another member.")
        staged = self._store.load_staged_membership(group_id)
        if staged is not None:
            if not any(item.kind == "removed" and item.recipient_user_id == user_id
                       for item in staged.publication.deliveries):
                raise ValueError("Sync the existing membership operation first.")
            self._publish(identity, token, staged)
            return
        if user_id not in roster:
            raise ValueError("The selected user is not an active member.")
        updated = replace(state, epoch=state.epoch + 1)
        next_roster = tuple(None if peer == user_id else peer for peer in roster)
        commit = self._signer(identity).sign(roster_context(group.summary, updated.epoch, next_roster, None))
        deliveries = [MembershipArtifact(uuid4(), user_id, "removed", b"")]
        deliveries.extend(MembershipArtifact(uuid4(), peer, "commit", commit)
                          for peer in next_roster if peer is not None and peer != identity.profile.id)
        publication = MembershipPublication(group_id, updated.epoch, next_roster, None, tuple(deliveries))
        self._stage_and_publish(identity, token, publication, updated)

    def _stage_and_publish(
        self, identity: LocalIdentity, token: str, publication: MembershipPublication, state: GroupState,
    ) -> None:
        operation = StagedMembership(publication, encode_state(state, publication.roster))
        self._store.stage_membership(operation)
        self._publish(identity, token, operation)

    def _publish(self, identity: LocalIdentity, token: str, operation: StagedMembership) -> None:
        publication = operation.publication
        group, previous, previous_roster = self.load(identity, publication.group_id)
        state, roster = decode_state(operation.snapshot)
        if (
            group.summary.founder_id != identity.profile.id
            or state != replace(previous, epoch=publication.epoch) or roster != publication.roster
        ):
            raise ValueError("The staged membership does not match the local group.")
        if (previous, previous_roster) == (state, roster):
            return  # Another window already applied the same staged publication.
        if state.epoch != previous.epoch + 1:
            raise ValueError("The staged roster revision is no longer next.")
        self._api.publish_membership(token, publication)
        _ = self._store.apply_membership(
            LocalGroup(group.summary, operation.snapshot, "confirmed"),
            AppliedMembership(publication.epoch, publication.roster), identity.profile.id,
            previous_epoch=previous.epoch, finish_stage=True,
        )

    def sync(self, identity: LocalIdentity, token: str) -> MembershipSyncResult:
        applied = deferred = 0
        for stage in self._store.list_staged_memberships():
            try:
                self._publish(identity, token, stage)
            except (ApiClientError, ValueError):
                deferred += 1
        deliveries = sorted(self._api.membership_inbox(token), key=lambda item: (item.group.id, item.epoch))
        directory: dict[str, bytes] | None = None
        for item in deliveries:
            delivery_id = item.artifact.delivery_id
            if item.artifact.recipient_user_id != identity.profile.id:
                raise ValueError("A membership delivery belongs to a different user.")
            current = self._store.load_membership(item.group.id)
            if self._store.membership_delivery_applied(delivery_id):
                self._api.acknowledge_membership(token, delivery_id)
                continue
            if item.artifact.kind == "welcome":
                ready = current is None or (not current.active and current.epoch < item.epoch)
            else:
                ready = current is not None and current.active and current.epoch + 1 == item.epoch
            if not ready:
                deferred += 1
                continue
            if item.artifact.kind != "removed" and directory is None:
                directory = self._directory(token)
            try:
                self._apply(identity, token, item, current, directory or {})
            except (ApiClientError, ValueError, KeyError, InvalidSignature, InvalidTag):
                deferred += 1
                continue
            self._api.acknowledge_membership(token, delivery_id)
            applied += 1
        return MembershipSyncResult(applied, deferred)

    def _apply(
        self, identity: LocalIdentity, token: str, item: MembershipDelivery,
        current: AppliedMembership | None, directory: dict[str, bytes],
    ) -> None:
        kind = item.artifact.kind
        if kind == "welcome":
            updated = self._open_welcome(identity, token, item, directory)
            snapshot = encode_state(updated, item.roster)
        else:
            group, state, roster = self.load(identity, item.group.id)
            if group.summary != item.group or current is None:
                raise ValueError("Membership update does not match the local group.")
            if kind == "removed":
                expected = tuple(None if peer == identity.profile.id else peer for peer in roster)
                if item.artifact.payload or item.invitation_id is not None or expected != item.roster:
                    raise ValueError("Invalid removal notification.")
                snapshot = b""
            else:
                self._verify_commit(item, roster, directory[item.group.founder_id])
                snapshot = encode_state(replace(state, epoch=item.epoch), item.roster)
        _ = self._store.apply_membership(
            LocalGroup(item.group, snapshot, "confirmed"),
            AppliedMembership(item.epoch, item.roster, active=kind != "removed"),
            identity.profile.id, previous_epoch=current.epoch if current is not None else None,
            delivery_id=item.artifact.delivery_id,
        )

    def _open_welcome(
        self, identity: LocalIdentity, token: str, item: MembershipDelivery, directory: dict[str, bytes],
    ) -> GroupState:
        invitation_id, package_id = item.invitation_id, item.package_id
        if invitation_id is None or package_id is None:
            raise ValueError("Welcome is missing its approved invitation context.")
        invitation = self._api.get_invitation(token, invitation_id)
        if (
            invitation.invitation_id != invitation_id or invitation.group_id != item.group.id
            or invitation.group_name != item.group.name or invitation.inviter_user_id != item.group.founder_id
            or invitation.invitee_user_id != identity.profile.id or invitation.status != "completed"
            or invitation.joined_epoch != item.epoch or not item.roster
            or item.roster[0] != item.group.founder_id or item.roster[-1] != identity.profile.id
            or item.roster.count(identity.profile.id) != 1
        ):
            raise ValueError("Welcome does not match the completed invitation and roster.")
        package = self._store.load_invitation_package(identity.profile.id, invitation_id)
        if package is None or package.public_package.package_id != package_id:
            raise ValueError("No matching private package is saved for this Welcome.")
        context = welcome_context(item.group, item.epoch, item.roster, invitation_id, identity.profile.id, package_id)
        cipher = self._groups.open_welcome(
            package.private_package, directory[item.group.founder_id], context, item.artifact.payload,
        )
        return GroupState(item.group.id, item.group.name, item.epoch, identity.profile.id, cipher)

    @staticmethod
    def _verify_commit(item: MembershipDelivery, roster: LeafRoster, founder_key: bytes) -> None:
        if item.invitation_id is not None:
            if (item.roster[:-1] != roster or len(item.roster) != len(roster) + 1
                    or item.roster[-1] is None or item.roster[-1] in roster):
                raise ValueError("Invalid member addition.")
        else:
            if len(item.roster) != len(roster) or item.roster[0] != roster[0]:
                raise ValueError("Invalid member removal.")
            changes = [(old, new) for old, new in zip(roster, item.roster, strict=True) if old != new]
            if len(changes) != 1 or changes[0][0] is None or changes[0][1] is not None:
                raise ValueError("Invalid member removal.")
        Ed25519PublicKey.from_public_bytes(founder_key).verify(
            item.artifact.payload, roster_context(item.group, item.epoch, item.roster, item.invitation_id),
        )

    def _directory(self, token: str) -> dict[str, bytes]:
        return {user.profile.id: user.signing_public_key for user in self._api.list_users(token)}
