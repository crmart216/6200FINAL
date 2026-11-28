"""Tkinter signup, groups, directory, and invitations with one backend worker."""

import sqlite3
import tkinter as tk
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from enum import Enum, auto
from queue import Empty, Queue
from threading import Event, Thread
from tkinter import ttk
from typing import Literal, Protocol
from uuid import UUID

from .api_client import ApiHttpError, ApiMalformedResponseError, ApiTransportError
from .client_backend import GroupStateMismatch
from .models.group_summary import GroupSummary
from .models.membership import MembershipSyncResult
from .models.server_invitation import ServerInvitation
from .models.types import InvitationDecision
from .models.user_profile import UserProfile


class SignupBackend(Protocol):
    def get_registered_profile(self) -> UserProfile | None: ...

    def register(self, display_name: str) -> UserProfile: ...

    def list_users(self) -> list[UserProfile]: ...

    def list_groups(self) -> list[GroupSummary]: ...

    def list_pending_groups(self) -> list[GroupSummary]: ...

    def create_group(self, name: str) -> GroupSummary: ...

    def retry_group_creation(self, group_id: str) -> GroupSummary: ...

    def invite_user(self, group_id: str, user_id: str) -> ServerInvitation: ...

    def list_invitations(self) -> list[ServerInvitation]: ...

    def respond_to_invitation(self, invitation_id: UUID, decision: InvitationDecision) -> ServerInvitation: ...

    def complete_join(self, invitation_id: UUID) -> None: ...

    def remove_member(self, group_id: str, user_id: str) -> None: ...

    def sync_membership(self) -> MembershipSyncResult: ...

    def group_members(self, group_id: str) -> tuple[str, ...]: ...


@dataclass(frozen=True, slots=True)
class GroupLists:
    confirmed: tuple[GroupSummary, ...] = ()
    pending: tuple[GroupSummary, ...] = ()


@dataclass(frozen=True, slots=True)
class GroupRequest:
    value: str
    retry: bool = False


@dataclass(frozen=True, slots=True)
class GroupResult:
    lists: GroupLists | None
    status: str = ""


@dataclass(frozen=True, slots=True)
class MembershipRequest:
    action: Literal["members", "join", "remove", "sync"]
    group_id: str | None
    invitation_id: UUID | None = None
    user_id: str | None = None


@dataclass(frozen=True, slots=True)
class MembershipResult:
    request: MembershipRequest
    status: str
    groups: GroupLists | None = None
    members: tuple[str, ...] | None = None
    invitations: tuple[ServerInvitation, ...] | None = None


@dataclass(frozen=True, slots=True)
class SignupResult:
    profile: UserProfile | None = None
    error: str | None = None
    groups: GroupResult | None = None


class _Command(Enum):
    REFRESH_DIRECTORY = auto()
    REFRESH_INVITATIONS = auto()


@dataclass(frozen=True, slots=True)
class DirectoryResult:
    users: tuple[UserProfile, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class InviteRequest:
    group_id: str
    user_id: str


@dataclass(frozen=True, slots=True)
class DecisionRequest:
    invitation_id: UUID
    decision: InvitationDecision


@dataclass(frozen=True, slots=True)
class InvitationResult:
    items: tuple[ServerInvitation, ...] = ()
    sent: ServerInvitation | None = None
    error: str | None = None
    decision_id: UUID | None = None


def _signup_error(error: Exception) -> str:
    match error:
        case ApiTransportError(timed_out=True):
            return "Signup timed out. Try again."
        case ApiTransportError():
            return "Could not connect to the signup server."
        case ApiHttpError(status_code=404):
            return "Public signup is unavailable."
        case ApiHttpError(status_code=409):
            return "This account already exists on the server."
        case ApiHttpError(status_code=422):
            return "The server rejected signup. Check the name and try again."
        case ApiHttpError(status_code=429):
            return "Too many signup attempts. Wait before trying again."
        case ApiHttpError(status_code=503):
            return "Signup is temporarily unavailable. Try again later."
        case ApiMalformedResponseError():
            return "The server returned an invalid signup response."
        case sqlite3.Error():
            return "Could not save this account on this device."
        case ValueError():
            return "Check the display name. To resume signup, use the same name as before."
        case _:
            return "Could not complete signup."


def _directory_error(error: Exception) -> str:
    match error:
        case ApiTransportError():
            return "Could not reach the server. Try Refresh again."
        case ApiHttpError(status_code=401):
            return "The server rejected this client's saved credentials."
        case ApiHttpError(status_code=429):
            return "Too many directory requests. Wait before refreshing again."
        case _:
            return "Could not refresh available users. Try again."


def _group_error(error: Exception) -> str:
    match error:
        case GroupStateMismatch():
            return str(error)
        case ApiTransportError():
            return "Could not reach the server. Retry the pending group."
        case ApiHttpError(status_code=409):
            return "The server reported a group conflict."
        case ApiHttpError(status_code=401):
            return "The server rejected this client's saved credentials."
        case ApiMalformedResponseError():
            return "The server returned an invalid group registration."
        case sqlite3.Error():
            return "Could not save the group on this device."
        case ValueError():
            return "Enter a nonblank group name without NUL, or select a pending group."
        case _:
            return "Could not register the group. Retry it if it is pending."


def _invitation_error(error: Exception) -> str:
    match error:
        case ApiTransportError():
            return "Could not reach the invitation server."
        case ApiHttpError(status_code=401):
            return "The server rejected this client's saved credentials."
        case ApiHttpError(status_code=429):
            return "Too many invitation requests. Wait before trying again."
        case ApiHttpError(status_code=409):
            return "The server reported an invitation conflict."
        case ApiHttpError(status_code=403 | 404):
            return "The group or recipient is unavailable for this invitation."
        case ApiMalformedResponseError():
            return "The server returned invalid invitation data."
        case sqlite3.Error():
            return "Could not save the invitation decision on this device."
        case _:
            return "Could not complete the invitation request."


class SignupWorker:
    """Open, use, and close a backend on one thread. Results contain only UI data."""

    def __init__(self, open_backend: Callable[[], AbstractContextManager[SignupBackend]]) -> None:
        self.results: Queue[SignupResult | DirectoryResult | GroupResult | InvitationResult | MembershipResult] = Queue()
        self._requests: Queue[str | _Command | GroupRequest | InviteRequest | DecisionRequest | MembershipRequest | None] = Queue()
        self._stopping: Event = Event()
        self._thread: Thread = Thread(target=self._run, args=(open_backend,), name="signup", daemon=False)
        self._thread.start()

    def submit(self, display_name: str) -> None:
        self._requests.put(display_name)

    def refresh_directory(self) -> None:
        self._requests.put(_Command.REFRESH_DIRECTORY)

    def submit_group(self, request: GroupRequest) -> None:
        self._requests.put(request)

    def refresh_invitations(self) -> None:
        self._requests.put(_Command.REFRESH_INVITATIONS)

    def invite_user(self, request: InviteRequest) -> None:
        self._requests.put(request)

    def respond_to_invitation(self, request: DecisionRequest) -> None:
        self._requests.put(request)

    def change_membership(self, request: MembershipRequest) -> None:
        self._requests.put(request)

    def close(self) -> None:
        if not self._stopping.is_set():
            self._stopping.set()
            self._requests.put(None)

    def join(self) -> None:
        self._thread.join()

    def _run(self, open_backend: Callable[[], AbstractContextManager[SignupBackend]]) -> None:
        try:
            with open_backend() as backend:
                if self._stopping.is_set():
                    return
                profile = backend.get_registered_profile()
                groups = self._load_groups(backend) if profile is not None else None
                self.results.put(SignupResult(profile=profile, groups=groups))
                while (request := self._requests.get()) is not None:
                    if self._stopping.is_set():
                        return
                    if isinstance(request, str):
                        try:
                            profile = backend.register(request)
                            self.results.put(SignupResult(profile=profile, groups=self._load_groups(backend)))
                        except Exception as error:
                            self.results.put(SignupResult(error=_signup_error(error)))
                    elif isinstance(request, GroupRequest):
                        self.results.put(self._register_group(backend, request))
                    elif isinstance(request, MembershipRequest):
                        self.results.put(self._membership(backend, request))
                    elif isinstance(request, (InviteRequest, DecisionRequest)) or request is _Command.REFRESH_INVITATIONS:
                        self.results.put(self._invitations(backend, request))
                    else:
                        try:
                            self.results.put(DirectoryResult(users=tuple(backend.list_users())))
                        except Exception as error:
                            self.results.put(DirectoryResult(error=_directory_error(error)))
        except Exception:
            self.results.put(SignupResult(error="Could not open local account data. Check the client settings."))


    @staticmethod
    def _invitations(
        backend: SignupBackend, request: InviteRequest | DecisionRequest | _Command
    ) -> InvitationResult:
        decision_id = request.invitation_id if isinstance(request, DecisionRequest) else None
        try:
            if isinstance(request, InviteRequest):
                return InvitationResult(sent=backend.invite_user(request.group_id, request.user_id))
            if isinstance(request, DecisionRequest):
                return InvitationResult(
                    sent=backend.respond_to_invitation(request.invitation_id, request.decision),
                    decision_id=request.invitation_id,
                )
            return InvitationResult(items=tuple(backend.list_invitations()))
        except Exception as error:
            return InvitationResult(error=_invitation_error(error), decision_id=decision_id)

    @staticmethod
    def _load_groups(backend: SignupBackend, status: str = "") -> GroupResult:
        try:
            groups = GroupLists(tuple(backend.list_groups()), tuple(backend.list_pending_groups()))
        except Exception:
            return GroupResult(None, f"{status} Could not load local groups.".strip())
        return GroupResult(groups, status)

    def _membership(self, backend: SignupBackend, request: MembershipRequest) -> MembershipResult:
        status = ""
        invitations: tuple[ServerInvitation, ...] | None = None
        try:
            match request:
                case MembershipRequest("members", str() as group_id):
                    return MembershipResult(request, "", members=backend.group_members(group_id))
                case MembershipRequest("join", _, UUID() as invitation_id):
                    backend.complete_join(invitation_id)
                    status = "Join published. The invitee can sync membership."
                case MembershipRequest("remove", str() as group_id, _, str() as user_id):
                    backend.remove_member(group_id, user_id)
                    status = "Member removed."
                case MembershipRequest("sync"):
                    result = backend.sync_membership()
                    status = f"Membership synced. Applied: {result.applied}. Deferred: {result.deferred}."
                case _:
                    raise ValueError("Invalid membership action.")
        except ApiTransportError:
            status = "Could not reach the server. Use Sync membership to retry."
        except ApiHttpError:
            status = "The server rejected membership sync or publication."
        except Exception:
            status = "Could not apply membership. Check the saved group and retry sync."

        if request.action == "join" and status.startswith("Join published"):
            try:
                invitations = tuple(backend.list_invitations())
            except Exception:
                pass
        groups = self._load_groups(backend).lists
        members: tuple[str, ...] | None = None
        if request.group_id is not None:
            try:
                members = backend.group_members(request.group_id)
            except Exception:
                pass
        return MembershipResult(request, status, groups, members, invitations)

    def _register_group(self, backend: SignupBackend, request: GroupRequest) -> GroupResult:
        try:
            if request.retry:
                _ = backend.retry_group_creation(request.value)
            else:
                _ = backend.create_group(request.value)
        except Exception as error:
            return self._load_groups(backend, _group_error(error))
        return self._load_groups(backend, "Group registered.")


@dataclass(frozen=True, slots=True)
class SignupState:
    status: str = ""
    show_form: bool = False
    can_submit: bool = False
    profile: UserProfile | None = None
    users: tuple[UserProfile, ...] = ()
    directory_status: str = ""
    refreshing: bool = False
    groups: GroupLists = GroupLists()
    group_status: str = ""
    group_busy: bool = False

    selected_group_id: str | None = None
    selected_user_id: str | None = None
    invitations: tuple[ServerInvitation, ...] = ()
    invitation_status: str = ""
    invitation_busy: bool = False

    selected_invitation_id: UUID | None = None
    decisions_needing_refresh: frozenset[UUID] = frozenset()

    members: tuple[str, ...] = ()
    membership_status: str = ""
    membership_busy: bool = False

    def can_decide(self) -> bool:
        invitation_id = self.selected_invitation_id
        return (
            not self.invitation_busy and invitation_id is not None
            and invitation_id not in self.decisions_needing_refresh
            and any(item.invitation_id == invitation_id and item.status == "pending" for item in self.incoming())
        )

    def incoming(self) -> tuple[ServerInvitation, ...]:
        profile = self.profile
        if profile is None:
            return ()
        return tuple(item for item in self.invitations if item.invitee_user_id == profile.id)

    def outgoing(self) -> tuple[ServerInvitation, ...]:
        profile = self.profile
        if profile is None:
            return ()
        return tuple(item for item in self.invitations if item.inviter_user_id == profile.id)


class SignupController:
    """Coordinate submission and results on the UI thread."""

    def __init__(self, worker: SignupWorker, render: Callable[[SignupState], None]) -> None:
        self._worker: SignupWorker = worker
        self._render: Callable[[SignupState], None] = render
        self._state: SignupState = SignupState(status="Checking local account…")
        self._closed: bool = False
        self._render(self._state)

    def submit(self, display_name: str) -> None:
        if self._closed or not self._state.can_submit:
            return
        self._show(SignupState(status="Creating account…", show_form=True))
        self._worker.submit(display_name)

    def refresh_directory(self) -> None:
        if self._closed or self._state.profile is None or self._state.refreshing:
            return
        self._show(replace(self._state, directory_status="Loading available users…", refreshing=True))
        self._worker.refresh_directory()

    def create_group(self, name: str) -> None:
        self._submit_group(GroupRequest(name))

    def retry_group_creation(self, group_id: str) -> None:
        if any(group.id == group_id for group in self._state.groups.pending):
            self._submit_group(GroupRequest(group_id, retry=True))

    def _submit_group(self, request: GroupRequest) -> None:
        if self._closed or self._state.profile is None or self._state.group_busy:
            return
        self._show(replace(self._state, group_status="Registering group…", group_busy=True))
        self._worker.submit_group(request)

    def select_group(self, group_id: str | None) -> None:
        if self._closed or group_id == self._state.selected_group_id:
            return
        if group_id is None or any(group.id == group_id for group in self._state.groups.confirmed):
            self._show(replace(self._state, selected_group_id=group_id, members=()))
            if group_id is not None:
                self._worker.change_membership(MembershipRequest("members", group_id))

    def select_user(self, user_id: str | None) -> None:
        if self._closed or user_id == self._state.selected_user_id:
            return
        if user_id is None or any(user.id == user_id for user in self._state.users):
            self._show(replace(self._state, selected_user_id=user_id))

    def invite_user(self) -> None:
        group_id, user_id = self._state.selected_group_id, self._state.selected_user_id
        if self._closed or self._state.profile is None or self._state.invitation_busy:
            return
        if group_id is not None and user_id is not None:
            self._show(replace(self._state, invitation_status="Sending invitation…", invitation_busy=True))
            self._worker.invite_user(InviteRequest(group_id, user_id))

    def refresh_invitations(self) -> None:
        if self._closed or self._state.profile is None or self._state.invitation_busy:
            return
        self._show(replace(self._state, invitation_status="Loading invitations…", invitation_busy=True))
        self._worker.refresh_invitations()

    def select_invitation(self, invitation_id: UUID | None) -> None:
        if self._closed or invitation_id == self._state.selected_invitation_id:
            return
        if invitation_id is None or any(item.invitation_id == invitation_id for item in self._state.incoming()):
            self._show(replace(self._state, selected_invitation_id=invitation_id))

    def respond_to_invitation(self, decision: InvitationDecision) -> None:
        invitation_id = self._state.selected_invitation_id
        if self._closed or invitation_id is None or not self._state.can_decide():
            return
        self._show(replace(self._state, invitation_status="Saving decision…", invitation_busy=True))
        self._worker.respond_to_invitation(DecisionRequest(invitation_id, decision))

    def _show_invitations(self, result: InvitationResult) -> None:
        needs_refresh: frozenset[UUID] = self._state.decisions_needing_refresh
        if result.error is not None:
            message = result.error
            if result.decision_id is not None:
                needs_refresh = needs_refresh | {result.decision_id}
                message = f"{message} Refresh invitations before trying again."
            self._show(replace(
                self._state, invitation_status=message, invitation_busy=False,
                decisions_needing_refresh=needs_refresh,
            ))
            return
        items = self._state.invitations if result.sent is not None else result.items
        rows = {item.invitation_id: item for item in items}
        if result.sent is not None:
            rows[result.sent.invitation_id] = result.sent
            status = f"Invitation status: {result.sent.status}."
            if result.decision_id is not None and result.sent.status in ("accepted", "claimed"):
                status += " Waiting for group setup."
        else:
            needs_refresh = frozenset()
            status = "" if rows else "No invitations."
        selected = self._state.selected_invitation_id
        self._show(replace(
            self._state, invitations=tuple(rows.values()), invitation_status=status, invitation_busy=False,
            selected_invitation_id=selected if selected in rows else None,
            decisions_needing_refresh=needs_refresh,
        ))

    def complete_join(self, invitation_id: UUID) -> None:
        invitation = next((item for item in self._state.outgoing() if item.invitation_id == invitation_id), None)
        if invitation is not None and invitation.status in ("accepted", "claimed"):
            self._change_membership(MembershipRequest("join", invitation.group_id, invitation_id))

    def remove_member(self, user_id: str) -> None:
        profile, group_id = self._state.profile, self._state.selected_group_id
        if (
            group_id is not None and profile is not None and user_id != profile.id and user_id in self._state.members
            and any(group.id == group_id and group.founder_id == profile.id for group in self._state.groups.confirmed)
        ):
            self._change_membership(MembershipRequest("remove", group_id, user_id=user_id))

    def sync_membership(self) -> None:
        self._change_membership(MembershipRequest("sync", self._state.selected_group_id))

    def _change_membership(self, request: MembershipRequest) -> None:
        if self._closed or self._state.profile is None or self._state.membership_busy:
            return
        self._show(replace(self._state, membership_busy=True, membership_status="Working on membership…"))
        self._worker.change_membership(request)

    def _show_membership(self, result: MembershipResult) -> None:
        selected = self._state.selected_group_id
        members = self._state.members
        if result.request.group_id == selected and result.members is not None:
            members = result.members
        if result.request.action == "members":
            if result.request.group_id == selected and (members != self._state.members or result.status):
                self._show(replace(self._state, members=members, membership_status=result.status))
            return
        groups = result.groups or self._state.groups
        if not any(group.id == selected for group in groups.confirmed):
            selected, members = None, ()
        self._show(replace(
            self._state, groups=groups, selected_group_id=selected, members=members,
            membership_status=result.status, membership_busy=False,
            invitations=self._state.invitations if result.invitations is None else result.invitations,
        ))
        if selected is not None and selected != result.request.group_id:
            self._worker.change_membership(MembershipRequest("members", selected))

    def poll(self) -> None:
        if self._closed:
            return
        try:
            result = self._worker.results.get_nowait()
        except Empty:
            return
        if isinstance(result, MembershipResult):
            self._show_membership(result)
        elif isinstance(result, InvitationResult):
            self._show_invitations(result)
        elif isinstance(result, DirectoryResult):
            if result.error is not None:
                self._show(replace(self._state, directory_status=result.error, refreshing=False))
            else:
                status = "" if result.users else "No other users are registered."
                selected = self._state.selected_user_id
                if not any(user.id == selected for user in result.users):
                    selected = None
                self._show(replace(
                    self._state, users=result.users, selected_user_id=selected, directory_status=status, refreshing=False,
                ))
        elif isinstance(result, GroupResult):
            groups = result.lists or self._state.groups
            selected = self._state.selected_group_id
            if not any(group.id == selected for group in groups.confirmed):
                selected = None
            self._show(replace(
                self._state, groups=groups, selected_group_id=selected,
                group_status=result.status, group_busy=False,
            ))
        elif result.profile is not None:
            groups = result.groups or GroupResult(None)
            self._show(SignupState(
                profile=result.profile, directory_status="Click Refresh to load available users.",
                groups=groups.lists or GroupLists(), group_status=groups.status,
            ))
        elif result.error is None or self._state.show_form:
            self._show(SignupState(status=result.error or "", show_form=True, can_submit=True))
        else:
            self._show(SignupState(status=result.error))

    def close(self) -> None:
        self._closed = True
        self._worker.close()

    def _show(self, state: SignupState) -> None:
        self._state = state
        self._render(state)


class SignupFrontend:
    """Show signup or the restored account on the Tkinter thread."""

    def __init__(self, root: tk.Tk, worker: SignupWorker) -> None:
        self._root: tk.Tk = root
        root.title("6200 Group Chat")
        root.geometry("760x660")
        root.minsize(600, 570)
        ttk.Style(root).configure("Title.TLabel", font=("TkDefaultFont", 17, "bold"))

        card = ttk.Frame(root, padding=24)
        card.place(relx=0.5, rely=0.45, anchor="center", relwidth=0.88)
        ttk.Label(card, text="6200 Group Chat", style="Title.TLabel").pack(anchor="w")
        self._form: ttk.Frame = ttk.Frame(card)
        ttk.Label(self._form, text="Display name").pack(anchor="w", pady=(22, 4))
        self._name: ttk.Entry = ttk.Entry(self._form, width=36)
        self._name.pack(fill="x")
        self._button: ttk.Button = ttk.Button(self._form, text="Register", command=self._submit)
        self._button.pack(anchor="w", pady=(10, 4))
        _ = self._name.bind("<Return>", lambda _event: self._submit())
        self._status: tk.StringVar = tk.StringVar(master=root)
        self._status_label: ttk.Label = ttk.Label(card, textvariable=self._status, wraplength=370)
        self._status_label.pack(anchor="w", pady=(10, 0))

        self._membership_bar: ttk.Frame = ttk.Frame(card)
        self._sync: ttk.Button = ttk.Button(
            self._membership_bar, text="Sync membership", command=lambda: self._controller.sync_membership(),
        )
        self._sync.pack(side="left")
        self._membership_status: tk.StringVar = tk.StringVar(master=root)
        ttk.Label(self._membership_bar, textvariable=self._membership_status, wraplength=390).pack(
            side="left", padx=(8, 0),
        )
        self._tabs: ttk.Notebook = ttk.Notebook(card)
        groups = ttk.Frame(self._tabs, padding=8)
        self._directory: ttk.Frame = ttk.Frame(self._tabs, padding=8)
        self._tabs.add(groups, text="Your groups")
        self._tabs.add(self._directory, text="Available users")
        self._invitation_tab: ttk.Frame = ttk.Frame(self._tabs, padding=8)
        self._tabs.add(self._invitation_tab, text="Invitations")
        ttk.Label(groups, text="Group name").pack(anchor="w")
        self._group_name: ttk.Entry = ttk.Entry(groups)
        self._group_name.pack(fill="x")
        self._create_button: ttk.Button = ttk.Button(groups, text="Create group", command=self._create_group)
        self._create_button.pack(anchor="w", pady=(4, 6))
        self._confirmed: ttk.Treeview = ttk.Treeview(
            groups, columns=("name", "id"), show="headings", height=4, selectmode="browse",
        )
        self._confirmed.heading("name", text="Group name")
        self._confirmed.heading("id", text="Group ID")
        self._confirmed.pack(fill="x")
        _ = self._confirmed.bind("<<TreeviewSelect>>", lambda _event: self._select_group())
        ttk.Label(groups, text="Applied members").pack(anchor="w", pady=(6, 0))
        self._members: ttk.Combobox = ttk.Combobox(groups, state="readonly")
        self._members.pack(fill="x")
        _ = self._members.bind("<<ComboboxSelected>>", lambda _event: self._update_membership_buttons())
        self._remove_member: ttk.Button = ttk.Button(groups, text="Remove member", command=self._remove_selected_member)
        self._remove_member.pack(anchor="w", pady=(4, 0))
        self._shown_members: tuple[str, ...] = ()
        self._membership_busy: bool = False
        self._may_remove: bool = False
        self._ready_joins: frozenset[str] = frozenset()
        ttk.Label(groups, text="Pending registration").pack(anchor="w", pady=(6, 0))
        self._pending: ttk.Treeview = ttk.Treeview(
            groups, columns=("name", "id"), show="headings", height=3, selectmode="browse"
        )
        self._pending.heading("name", text="Group name")
        self._pending.heading("id", text="Group ID")
        self._pending.pack(fill="x")
        self._retry_button: ttk.Button = ttk.Button(groups, text="Retry", command=self._retry_group)
        self._retry_button.pack(anchor="w", pady=(4, 0))
        _ = self._pending.bind("<<TreeviewSelect>>", lambda _event: self._update_retry())
        self._group_status: tk.StringVar = tk.StringVar(master=root)
        ttk.Label(groups, textvariable=self._group_status, wraplength=430).pack(anchor="w")
        self._shown_groups: GroupLists = GroupLists()
        self._group_busy: bool = False
        ttk.Label(self._directory, text="Available users").pack(anchor="w")
        table = ttk.Frame(self._directory)
        table.pack(fill="x", pady=(4, 0))
        self._users: ttk.Treeview = ttk.Treeview(
            table, columns=("name", "id"), show="headings", height=5, selectmode="browse",
        )
        _ = self._users.bind("<<TreeviewSelect>>", lambda _event: self._select_user())
        self._users.heading("name", text="Display name")
        self._users.heading("id", text="User ID")
        _ = self._users.column("name", width=145)
        _ = self._users.column("id", width=280)
        def scroll(action: str, amount: str, units: Literal["units", "pages"] = "units") -> None:
            if action == "moveto":
                self._users.yview_moveto(float(amount))
            else:
                self._users.yview_scroll(int(amount), units)

        scrollbar = ttk.Scrollbar(table, orient="vertical", command=scroll)
        _ = self._users.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self._users.pack(side="left", fill="x", expand=True)
        self._refresh_button: ttk.Button = ttk.Button(self._directory, text="Refresh", command=self._refresh)
        self._refresh_button.pack(anchor="w", pady=(6, 0))
        self._directory_status: tk.StringVar = tk.StringVar(master=root)
        ttk.Label(self._directory, textvariable=self._directory_status, wraplength=370).pack(anchor="w")
        self._rendered_users: tuple[UserProfile, ...] = ()

        self._invite_target: tk.StringVar = tk.StringVar(master=root)
        ttk.Label(self._directory, textvariable=self._invite_target).pack(anchor="w", pady=(6, 0))
        self._invite_button: ttk.Button = ttk.Button(self._directory, text="Invite", command=self._invite)
        self._invite_button.pack(anchor="w")

        self._invitation_status: tk.StringVar = tk.StringVar(master=root)
        ttk.Label(self._directory, textvariable=self._invitation_status, wraplength=430).pack(anchor="w")
        ttk.Label(self._invitation_tab, textvariable=self._invitation_status, wraplength=430).pack(anchor="w")
        self._invitation_refresh: ttk.Button = ttk.Button(
            self._invitation_tab, text="Refresh", command=self._refresh_invitations,
        )
        self._invitation_refresh.pack(anchor="w", pady=(0, 6))
        self._incoming: ttk.Treeview = self._invitation_table(self._invitation_tab, "Incoming", "From")
        _ = self._incoming.bind("<<TreeviewSelect>>", lambda _event: self._select_invitation())
        decisions = ttk.Frame(self._invitation_tab)
        decisions.pack(fill="x", pady=(0, 8))
        self._accept: ttk.Button = ttk.Button(
            decisions, text="Accept", command=lambda: self._controller.respond_to_invitation("accept"),
        )
        self._accept.pack(side="left")
        self._decline: ttk.Button = ttk.Button(
            decisions, text="Decline", command=lambda: self._controller.respond_to_invitation("decline"),
        )
        self._decline.pack(side="left", padx=(6, 0))
        self._decision_hint: tk.StringVar = tk.StringVar(master=root)
        ttk.Label(decisions, textvariable=self._decision_hint).pack(side="left", padx=(8, 0))
        self._outgoing: ttk.Treeview = self._invitation_table(self._invitation_tab, "Outgoing", "To")
        _ = self._outgoing.bind("<<TreeviewSelect>>", lambda _event: self._update_membership_buttons())
        self._join: ttk.Button = ttk.Button(
            self._invitation_tab, text="Complete join", command=self._complete_selected_join,
        )
        self._join.pack(anchor="w")
        self._shown_invitations: tuple[ServerInvitation, ...] = ()
        self._invitation_users: tuple[UserProfile, ...] = ()

        self._controller: SignupController = SignupController(worker, self._render)
        self._poll_id: str = root.after(50, self._poll)
        _ = root.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def _invitation_table(parent: ttk.Frame, title: str, peer_heading: str) -> ttk.Treeview:
        ttk.Label(parent, text=title).pack(anchor="w")
        tree = ttk.Treeview(parent, columns=("group", "peer", "status", "id"), show="headings", height=4)
        for column, label, width in (
            ("group", "Group", 110), ("peer", peer_heading, 135),
            ("status", "Status", 190), ("id", "Invitation ID", 220),
        ):
            tree.heading(column, text=label)
            _ = tree.column(column, width=width)
        tree.pack(fill="x", pady=(2, 8))
        return tree

    def _select_group(self) -> None:
        self._controller.select_group(next(iter(self._confirmed.selection()), None))

    def _select_user(self) -> None:
        self._controller.select_user(next(iter(self._users.selection()), None))

    def _invite(self) -> None:
        self._controller.invite_user()

    def _refresh_invitations(self) -> None:
        self._controller.refresh_invitations()

    def _select_invitation(self) -> None:
        selected = next(iter(self._incoming.selection()), None)
        self._controller.select_invitation(UUID(selected) if selected is not None else None)

    def _submit(self) -> None:
        self._controller.submit(self._name.get())

    def _refresh(self) -> None:
        self._controller.refresh_directory()

    def _create_group(self) -> None:
        self._controller.create_group(self._group_name.get())

    def _retry_group(self) -> None:
        selection = self._pending.selection()
        if selection:
            self._controller.retry_group_creation(selection[0])

    def _update_retry(self) -> None:
        enabled = bool(self._pending.selection()) and not self._group_busy
        _ = self._retry_button.configure(state="normal" if enabled else "disabled")

    def _complete_selected_join(self) -> None:
        selected = self._outgoing.selection()
        if selected:
            self._controller.complete_join(UUID(selected[0]))

    def _remove_selected_member(self) -> None:
        index = self._members.current()
        if 0 <= index < len(self._shown_members):
            self._controller.remove_member(self._shown_members[index])

    def _update_membership_buttons(self) -> None:
        selected = self._outgoing.selection()
        may_join = bool(selected) and selected[0] in self._ready_joins
        _ = self._join.configure(state="normal" if may_join and not self._membership_busy else "disabled")
        may_remove = self._may_remove and self._members.current() >= 0 and not self._membership_busy
        _ = self._remove_member.configure(state="normal" if may_remove else "disabled")

    def _render_membership(self, state: SignupState) -> None:
        profile = state.profile
        if profile is None:
            return
        self._membership_status.set(state.membership_status)
        self._membership_busy = state.membership_busy
        self._may_remove = any(
            group.id == state.selected_group_id and group.founder_id == profile.id for group in state.groups.confirmed
        )
        self._ready_joins = frozenset(
            str(item.invitation_id) for item in state.outgoing() if item.status in ("accepted", "claimed")
        )
        members = tuple(user_id for user_id in state.members if user_id != profile.id)
        if members != self._shown_members:
            names = {user.id: user.display_name for user in state.users}
            _ = self._members.configure(values=tuple(
                f"{names[user_id]} ({user_id})" if user_id in names else user_id for user_id in members
            ))
            self._members.set("")
            self._shown_members = members
        _ = self._sync.configure(state="disabled" if state.membership_busy else "normal")
        self._update_membership_buttons()

    def _poll(self) -> None:
        self._controller.poll()
        self._poll_id = self._root.after(50, self._poll)

    def _render(self, state: SignupState) -> None:
        status = state.status if state.profile is None else f"Signed in as {state.profile.display_name}"
        self._status.set(status)
        if not state.show_form:
            self._form.pack_forget()
            if state.profile is not None:
                self._membership_bar.pack(fill="x", pady=(6, 0))
                self._tabs.pack(fill="x", pady=(12, 0))
                self._render_groups(state)
                self._render_directory(state)
                self._render_invitations(state)
                self._render_membership(state)
            return
        was_hidden = not self._form.winfo_manager()
        self._form.pack(fill="x", before=self._status_label)
        widget_state = "normal" if state.can_submit else "disabled"
        _ = self._name.configure(state=widget_state)
        _ = self._button.configure(state=widget_state)
        if was_hidden:
            self._name.focus_set()

    def _render_groups(self, state: SignupState) -> None:
        self._group_status.set(state.group_status)
        self._group_busy = state.group_busy
        _ = self._create_button.configure(state="disabled" if state.group_busy else "normal")
        if state.groups != self._shown_groups:
            self._confirmed.delete(*self._confirmed.get_children())
            for group in state.groups.confirmed:
                _ = self._confirmed.insert("", "end", iid=group.id, values=(group.name, group.id))
            if state.selected_group_id is not None:
                self._confirmed.selection_set(state.selected_group_id)
            self._pending.delete(*self._pending.get_children())
            for group in state.groups.pending:
                _ = self._pending.insert("", "end", iid=group.id, values=(group.name, group.id))
            self._shown_groups = state.groups
        self._update_retry()

    def _render_directory(self, state: SignupState) -> None:
        self._directory_status.set(state.directory_status)
        _ = self._refresh_button.configure(state="disabled" if state.refreshing else "normal")
        if state.users == self._rendered_users:
            return
        self._users.delete(*self._users.get_children())
        for user in state.users:
            _ = self._users.insert("", "end", iid=user.id, values=(user.display_name, user.id))
        if state.selected_user_id is not None:
            self._users.selection_set(state.selected_user_id)
        self._rendered_users = state.users

    def _render_invitations(self, state: SignupState) -> None:
        group_name = next((group.name for group in state.groups.confirmed if group.id == state.selected_group_id), None)
        self._invite_target.set(
            f"Selected group: {group_name}" if group_name is not None else "Select a group in Your groups."
        )
        can_invite = group_name is not None and state.selected_user_id is not None and not state.invitation_busy
        _ = self._invite_button.configure(state="normal" if can_invite else "disabled")
        _ = self._invitation_refresh.configure(state="disabled" if state.invitation_busy else "normal")
        self._invitation_status.set(state.invitation_status)
        decision_state = "normal" if state.can_decide() else "disabled"
        _ = self._accept.configure(state=decision_state)
        _ = self._decline.configure(state=decision_state)
        self._decision_hint.set("Waiting for group setup" if any(
            item.invitation_id == state.selected_invitation_id and item.status in ("accepted", "claimed")
            for item in state.incoming()
        ) else "")
        if state.invitations == self._shown_invitations and state.users == self._invitation_users:
            return
        names = {user.id: user.display_name for user in state.users}
        for tree, items, incoming in (
            (self._incoming, state.incoming(), True),
            (self._outgoing, state.outgoing(), False),
        ):
            prior_selection = tree.selection()
            tree.delete(*tree.get_children())
            for item in items:
                peer = item.inviter_user_id if incoming else item.invitee_user_id
                status = item.status.capitalize()
                if incoming and item.status in ("accepted", "claimed"):
                    status += " · Waiting for group setup"
                _ = tree.insert(
                    "", "end", iid=str(item.invitation_id),
                    values=(item.group_name, names.get(peer, peer), status, str(item.invitation_id)),
                )
            if prior_selection and tree.exists(prior_selection[0]):
                tree.selection_set(prior_selection[0])
        if state.selected_invitation_id is not None and self._incoming.exists(str(state.selected_invitation_id)):
            self._incoming.selection_set(str(state.selected_invitation_id))
        self._shown_invitations = state.invitations
        self._invitation_users = state.users

    def close(self) -> None:
        self._controller.close()
        self._root.after_cancel(self._poll_id)
        self._root.destroy()
