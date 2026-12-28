import base64
import hmac
import io
import json
import logging
import re
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import qrcode

from flask import (
    Blueprint,
    Response,
    abort,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from app.api.container_updates import (
    ContainerUpdateStatus,
)
from app.api.aiostreams_templates import (
    AIOStreamsTemplateUpdates,
    TemplateUpdateError,
)
from app.api.container_updater import (
    ContainerUpdater,
)
from app.api.optional_services import (
    OptionalServiceManager,
)
from app.api.monitored_service_removal import (
    MonitoredServiceRemoval,
    connection_states,
)
from app.api.service_discovery import (
    ContainerServiceDiscovery,
)
from app.api.service_controller import ServiceController
from app.api.service_names import service_slug
from app.api.service_registry import ServiceRegistry
from app.api.service_status import ServiceStatus
from app.audio.guidance_status import audio_guidance_status
from app.audio.spatial_control import SpatialAudioController
from app.audio.windows_output import WindowsAudioOutput
from app.audio.windows_settings import WindowsSoundSettings
from app.cinema.state_monitor import cinema_state_monitor
from app.cinema_checkup import CinemaCheckup, CinemaCheckupError
from app.display.adapter import DisplayAdapter
from app.display.registry import DisplayRegistry
from app.display.restore import DisplayRestore
from app.display.selection import resolve_saved_display_target
from app.display.switcher import DisplaySwitcher
from app.emby_controller import EmbyController
from app.jellyfin_controller import JellyfinController
from app.kodi_controller import KodiController
from app.local_configuration import local_configuration
from app.windows_file_associations import (
    FileAssociationPickerError,
    open_m3u_player_picker,
)
from app.lifecycle import (
    keep_window_through_restart,
    signal_runtime_stop,
    spawn_restart_helper,
)
from app.media_server_identity import saved_address_notes
from app.media_manager import MediaManager
from app.media.title import (
    friendly_media_title,
    title_or_cleaned_filename,
)
from app.mpc_hc_controller import MpcHcController
from app.mpc_be_controller import MpcBeController
from app.desktop_client_launcher import (
    emby_theater_launcher,
    jellyfin_media_player_launcher,
    plex_desktop_launcher,
    vlc_launcher,
)
from app.mpv_controller import MpvController
from app.mpv_privilege_bridge import shared_elevated_bridge
from app.network_address import local_network_address
from app.nuvio_controller import NuvioController
from app.nuvio_bridge import nuvio_aiostreams_bridge
from app.onboarding import OnboardingAssistant, OnboardingError
from app.output_signal import OutputSignalReadModel
from app.now_playing_status import now_playing_status
from app.playback.history import PlaybackHistory
from app.product_identity import local_data_directory
from app.push_notifications import (
    PushNotificationError,
    push_notifier,
)
from app.playback.grace import STOP_GRACE_FIELDS
from app.playback.analysis_status import (
    playback_analysis_status,
)
from app.player_capabilities import PlayerCapabilityRegistry
from app.windows_file_associations import m3u_default_application
from app.player_guide_checks import (
    run_checks as run_player_guide_checks,
    run_nuvio_checks,
    run_server_checks,
    run_stremio_checks,
)
from app.player_guides import GUIDES as PLAYER_GUIDES, guide_for
from app.player_detection import (
    PlayerDetector,
    PlayerLocationError,
    apply_to_controllers,
)
from app.providers.failover import provider_failover_status
from app.pc_input import (
    DIRECTIONS as PC_INPUT_DIRECTIONS,
    media_key_pauser,
    pc_input,
    stremio_navigator,
)
from app.plex_controller import PlexController
from app.potplayer_controller import PotPlayerController
from app.port_protection import PortProtection, default_targets
from app.vlc_controller import VlcController
from app.mobile_tls import (
    MOBILE_TLS_PORT,
    MobileTlsCertificate,
    plain_mobile_allowed_for_tests,
)
from app.recovery_status import display_recovery_status
from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverUnavailableError,
)
from app.receivers.manager import ReceiverManager
from app.receivers.coordinator import ReceiverCoordinator
from app.receivers.discovery import ReceiverDiscovery
from app.secure_settings import (
    SecureSettingsError,
    SecureSettingsStore,
)
from app.security_compare import tokens_match
from app.setup_profile import (
    SetupProfileError,
    SetupProfileManager,
)
from app.stremio_controller import StremioController
from app.stremio_external_player import (
    STREMIO_EXTERNAL_PLAYER_CHOICES,
    STREMIO_EXTERNAL_PLAYER_DEFAULT,
)
from app.system_diagnostics import SystemDiagnostics
from app.televisions.android_tv import AndroidTVTelevision
from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
)
from app.televisions.lg_webos import LGWebOSTelevision
from app.televisions.manager import TelevisionManager
from app.televisions.samsung_tizen import SamsungTizenTelevision
from app.track_labels import with_clean_audio_labels


RESTART_STOP_DELAY_SECONDS = 0.4


def schedule_runtime_stop():

    # Spawn the restart helper first, then delay the stop so the
    # dashboard can still return "restarting" before Flask dies.
    timer = threading.Timer(
        RESTART_STOP_DELAY_SECONDS,
        signal_runtime_stop,
    )
    timer.daemon = True
    timer.start()


home = Blueprint("home", __name__)
history = Blueprint("history", __name__)

PLAYBACK_MONITOR_LABELS = {
    "AIOStreams": "Stremio player — direct AIOStreams",
    "UsenetStreamer": "UsenetStreamer service",
    "Nuvio": "Nuvio player — AIOStreams via StreamGaffer",
    "Jellyfin": "Jellyfin server — direct Sessions API",
    "Emby": "Emby server — direct Sessions API",
    "Plex": "Plex server — direct sessions API",
    "Kodi": "Kodi player — direct JSON-RPC API",
    "mpv": "mpv player — JSON IPC pipe",
    "VLC": "VLC player — direct web interface API",
    "MPC-HC": "MPC-HC player — local web interface",
    "MPC-BE": "MPC-BE player — local web interface",
    "PotPlayer": "PotPlayer — local getter-only Windows messages",
}

history_store = PlaybackHistory()
service_status = ServiceStatus()
container_update_status = ContainerUpdateStatus()

container_updater = ContainerUpdater(
    status_checker=container_update_status,
)

optional_service_manager = (
    OptionalServiceManager()
)

service_discovery = ContainerServiceDiscovery()
service_registry = ServiceRegistry()
service_controller = ServiceController()
stremio_controller = StremioController()
nuvio_controller = NuvioController(
    confirmed_versions_path=(
        local_data_directory()
        / NuvioController.CONFIRMED_VERSIONS_FILENAME
    ),
)
mpc_hc_controller = MpcHcController()
mpc_be_controller = MpcBeController()
vlc_controller = VlcController()
mpv_controller = MpvController()
potplayer_controller = PotPlayerController()
kodi_controller = KodiController()
jellyfin_controller = JellyfinController()
emby_controller = EmbyController()
plex_controller = PlexController()
jellyfin_media_player = jellyfin_media_player_launcher()
emby_theater = emby_theater_launcher()
plex_desktop = plex_desktop_launcher()
vlc_desktop = vlc_launcher()
nuvio_bridge = nuvio_aiostreams_bridge
aiostreams_template_updates = (
    AIOStreamsTemplateUpdates()
)
secure_settings_store = SecureSettingsStore()
television_manager = TelevisionManager()
receiver_manager = ReceiverManager()
# 8765 is OrionAPIServer.PORT (app/api/server.py imports this module,
# so the number cannot be imported from there).
port_protection = PortProtection(
    default_targets(
        (
            ("StreamGaffer", 8765),
            ("the phone apps' connection", MOBILE_TLS_PORT),
        ),
        (
            ("MPC-HC", mpc_hc_controller),
            ("MPC-BE", mpc_be_controller),
        ),
        # Only counted when the saved address is this PC itself.
        (
            ("Kodi", kodi_controller),
            ("VLC", VlcController()),
            ("Jellyfin", jellyfin_controller),
            ("Emby", emby_controller),
            ("Plex", PlexController()),
        ),
    ),
    own_names=("StreamGaffer", "the phone apps' connection"),
)
system_diagnostics = SystemDiagnostics(
    service_status=service_status,
    stremio_controller=stremio_controller,
    television_manager=television_manager,
    port_protection=port_protection,
    nuvio_controller=nuvio_controller,
)
setup_profile_manager = SetupProfileManager()
monitored_service_removal = MonitoredServiceRemoval(
    registry=service_registry,
    setup_profile=setup_profile_manager,
    secure_settings=secure_settings_store,
)
display_registry = DisplayRegistry()
windows_sound_settings = WindowsSoundSettings()
spatial_audio_controller = SpatialAudioController()
receiver_coordinator = ReceiverCoordinator()
receiver_discovery = ReceiverDiscovery()

(
    selected_device_name,
    selected_display_unavailable,
) = resolve_saved_display_target(
    MediaManager().get_selected_monitor_id
)

cinema_checkup = CinemaCheckup(
    diagnostics=system_diagnostics,
    setup_profile=setup_profile_manager,
    display=DisplayAdapter(
        selected_device_name,
        unavailable=selected_display_unavailable,
    ),
    display_recovery=DisplayRestore(
        adapter=DisplayAdapter(
            selected_device_name,
            unavailable=selected_display_unavailable,
        ),
        switcher=DisplaySwitcher(
            selected_device_name,
            unavailable=selected_display_unavailable,
        ),
    ),
    spatial_audio=spatial_audio_controller,
    history=history_store,
    receiver_coordinator=receiver_coordinator,
    nuvio=nuvio_controller,
)

container_update_token = (
    secrets.token_urlsafe(32)
)

optional_service_token = (
    secrets.token_urlsafe(32)
)

service_registration_token = (
    secrets.token_urlsafe(32)
)

monitored_service_token = (
    secrets.token_urlsafe(32)
)

history_management_token = (
    secrets.token_urlsafe(32)
)

history_token_cookie = "orion_history_token"

service_control_token = (
    secrets.token_urlsafe(32)
)

template_update_token = (
    secrets.token_urlsafe(32)
)

settings_management_token = (
    secrets.token_urlsafe(32)
)

audio_guidance_token = (
    secrets.token_urlsafe(32)
)

cinema_checkup_token = (
    secrets.token_urlsafe(32)
)

recovery_status_token = (
    secrets.token_urlsafe(32)
)

runtime_instance_id = (
    secrets.token_urlsafe(32)
)


def _require_loopback_request():

    if request.remote_addr not in {
        "127.0.0.1",
        "::1",
    }:
        abort(403)


def _refuse_browser_cross_site_request():

    # Loopback alone does not prove the caller is StreamGaffer's own
    # helper: any web page open in the user's browser can make the
    # browser POST to 127.0.0.1, and that request arrives from
    # loopback too. A browser always labels such a request - Origin on
    # a form or fetch POST, Sec-Fetch-Site on every request - and a
    # page cannot remove or forge those headers. The desktop window's
    # helper is plain Python (urllib) and sends neither, so a request
    # carrying either label is a web page, not the helper.
    if request.headers.get("Origin") is not None:
        abort(403)

    fetch_site = request.headers.get("Sec-Fetch-Site")

    if fetch_site is not None and fetch_site.strip().lower() != "none":
        abort(403)


def _launch_stremio():

    stremio_status = stremio_controller.status()
    receiver_result = {
        "status": "observe",
        "changed": False,
        "actions": [],
    }

    if stremio_status.get("can_launch"):
        try:
            receiver_result = receiver_coordinator.begin()
        except Exception:
            receiver_result = {
                "status": "failed",
                "changed": False,
                "actions": [],
            }

    result = stremio_controller.launch()

    if not result["ok"]:
        receiver_coordinator.restore()
    elif receiver_result.get("status") == "failed":
        result["message"] += (
            " Stremio opened, but StreamGaffer could not prepare the AVR."
        )

    return result


player_detector = PlayerDetector(cache_seconds=4)

# Each controller works out where its program is once, when StreamGaffer
# starts. Detection hands them anything found later (or typed in by hand).
_DETECTED_PLAYER_CONTROLLERS = {
    "stremio": stremio_controller,
    "nuvio": nuvio_controller,
    "mpc-hc": mpc_hc_controller,
    "mpc-be": mpc_be_controller,
    "kodi": kodi_controller,
    "jellyfin-media-player": jellyfin_media_player,
    "emby-theater": emby_theater,
    "plex": plex_desktop,
    "vlc": vlc_desktop,
}

# Setup's "playback monitoring" names -> detection ids.
_PROVIDER_PLAYER_IDS = {
    "Nuvio": "nuvio",
    "Kodi": "kodi",
    "mpv": "mpv",
    "VLC": "vlc",
    "MPC-HC": "mpc-hc",
    "MPC-BE": "mpc-be",
    "PotPlayer": "potplayer",
}

# A media server needs no program on this PC; its desktop app is only one
# way to use it.
_SERVER_CLIENT_IDS = {
    "jellyfin": "jellyfin-media-player",
    "emby": "emby-theater",
    "plex": "plex",
}


def _detected_players(fresh=False):

    try:
        rows = player_detector.detect(fresh=fresh)
    except Exception:

        # Detection must never take the dashboard down, but a broken
        # detector must not look identical to "no players installed"
        # either. Record why it failed, so the log can explain an empty
        # player list instead of it looking like a quiet PC.
        logging.getLogger(
            "orion.api"
        ).exception(
            "Player detection failed; reporting no players."
        )
        return []

    apply_to_controllers(rows, _DETECTED_PLAYER_CONTROLLERS)
    return rows


# Players whose address can point at another computer. Every other player
# runs on this PC, so once it is uninstalled nothing is left to use.
_PLAYER_HOST_FIELDS = {"kodi": "kodi_host", "vlc": "vlc_host"}


def _address_is_this_pc(address):
    """True for an empty address and for any way of naming this PC."""

    text = str(address or "").strip().casefold()

    if not text:
        return True

    host = text.split("://", 1)[-1].split("/", 1)[0]

    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]

    if host in {"localhost", "0.0.0.0", "::1"} or host.startswith("127."):
        return True

    try:
        own = {socket.gethostname().casefold()}
        own.update(
            address[4][0]
            for address in socket.getaddrinfo(socket.gethostname(), None)
        )
    except OSError:
        return False

    return host in own


def _player_is_remote(playback, identifier):
    """A Kodi or VLC whose saved address is another computer."""

    field = _PLAYER_HOST_FIELDS.get(identifier)

    return bool(field) and not _address_is_this_pc(playback.get(field))


def _player_visibility(profile, rows=None):
    """Which players' settings to show: ones found on this PC, plus any
    already in use, so nobody loses a setting they rely on.

    "In use" counts only while it can still work. A player that runs on
    this PC and has been uninstalled is not in use, even if it is still
    ticked or saved (test PC, 6 October 2026: uninstalling VLC and MPC-HC
    left both showing everywhere). Kodi and VLC on another computer stay,
    because they never needed to be installed here."""

    rows = _detected_players() if rows is None else rows
    show = {row["id"]: bool(row["installed"]) for row in rows}
    playback = (profile or {}).get("media", {}).get("playback", {})
    found_here = dict(show)

    def can_work(identifier):
        return bool(found_here.get(identifier)) or _player_is_remote(
            playback, identifier
        )

    in_use = set()

    for provider in (profile or {}).get("providers", []):
        if provider in _PROVIDER_PLAYER_IDS:
            in_use.add(_PROVIDER_PLAYER_IDS[provider])

    if playback.get("kodi_host"):
        in_use.add("kodi")

    if playback.get("vlc_host"):
        in_use.add("vlc")

    if playback.get("mpv_ipc"):
        in_use.add("mpv")

    external = str(playback.get("stremio_external_player") or "")

    if external in ("mpc-hc", "mpc-be", "vlc"):
        in_use.add(external)

    current = str(playback.get("player") or "").casefold()

    for identifier, name in (
        ("stremio", "stremio"),
        ("nuvio", "nuvio desktop"),
        ("mpc-hc", "mpc-hc"),
        ("mpc-be", "mpc-be"),
        ("jellyfin-media-player", "jellyfin media player"),
        ("emby-theater", "emby theater"),
    ):
        if current == name:
            in_use.add(identifier)

    for identifier in in_use:
        if can_work(identifier):
            show[identifier] = True

    # A server's own settings show only when an address is saved for it or
    # its desktop app is on this PC. Ticking it under Playback monitoring
    # does not count: the monitoring list can hold defaults the person never
    # chose, and it was making the whole section start open on a fresh
    # install (test PC, 5 October 2026).
    installed = {row["id"]: bool(row["installed"]) for row in rows}
    servers_in_use = False

    for server, client in _SERVER_CLIENT_IDS.items():
        host_saved = bool(playback.get(f"{server}_host"))
        show[server] = host_saved or installed.get(client, False)
        servers_in_use = servers_in_use or host_saved

    kodi_card = _player_is_remote(playback, "kodi") or installed.get(
        "kodi", False
    )
    show["kodi_card"] = kodi_card
    show["servers_in_use"] = servers_in_use
    show["any_server"] = any(show[server] for server in _SERVER_CLIENT_IDS)
    # The media-server section starts open only when there is something in it.
    show["servers_open"] = show["any_server"] or kodi_card
    return show


def _provider_visibility(show, providers, services=()):
    """Which entries of the playback-monitoring list to show: services
    always, players and servers only when they are here or already chosen."""

    visible = {}

    for provider in SetupProfileManager.SUPPORTED_PROVIDERS:
        if provider in _PROVIDER_PLAYER_IDS:
            visible[provider] = bool(show.get(_PROVIDER_PLAYER_IDS[provider]))
        elif provider.casefold() in _SERVER_CLIENT_IDS:
            visible[provider] = bool(show.get(provider.casefold()))
        else:
            # A service such as AIOStreams or UsenetStreamer shows only when
            # one is set up (or it is already ticked): UsenetStreamer was
            # offered on a PC that has never had it (test PC, 6 October).
            visible[provider] = provider.casefold() in {
                str(name).casefold() for name in services
            }

        # A service or server that is already ticked is never hidden from the
        # person. A player is different: _player_visibility already decided
        # whether it can still work, and an uninstalled one that is only
        # still ticked must go.
        if provider in (providers or []) and provider not in _PROVIDER_PLAYER_IDS:
            visible[provider] = True

    return visible


def _players_signature(rows):
    """A short fingerprint of which players are installed and which are too
    old. The page compares it with a fresh detection, so Detect players knows
    when the lists on the page are out of date (test PC, 6 October 2026: an
    uninstall left a red alert up until the window was reopened by hand)."""

    return "|".join(
        f"{row['id']}={int(bool(row['installed']))}{int(bool(row.get('outdated')))}"
        for row in sorted(rows, key=lambda row: row["id"])
    )


def _player_detection_context(profile=None):

    rows = _detected_players()
    show = _player_visibility(profile, rows)
    return {
        "detected_players": rows,
        "detected_signature": _players_signature(rows),
        "player_show": show,
        "provider_visible": _provider_visibility(
            show,
            (profile or {}).get("providers", []),
            [
                service.get("name", "")
                for service in (profile or {}).get("services", [])
                if isinstance(service, dict)
            ],
        ),
        "player_detection_token": settings_management_token,
        "guided_players": _guided_player_links(rows),
    }


def _apply_installed_player_defaults(profile):
    """Finishing the wizard should leave StreamGaffer actually watching the
    players this PC has. Found on the test PC (5 October 2026): Stremio's
    external player was MPC-BE, but MPC-BE was not ticked under Playback
    monitoring, so nothing was detected and nothing told the person why.

    - Players that need nothing more than being installed are ticked for
      monitoring (kept alongside anything already ticked).
    - Players that need an address are ticked only when one was typed in.
    - Stremio's external player is moved to one that is installed, if the
      saved one is not.
    """

    rows = _detected_players()
    installed = {row["id"] for row in rows if row["installed"]}
    playback = profile["media"]["playback"]
    providers = list(profile.get("providers", []))

    def tick(name):
        if name not in providers:
            providers.append(name)

    for provider, identifier in _PROVIDER_PLAYER_IDS.items():
        if identifier not in installed:
            continue

        needs_address = {
            "kodi": playback.get("kodi_host"),
            "vlc": playback.get("vlc_host"),
            "mpv": playback.get("mpv_ipc"),
        }

        if identifier in needs_address and not needs_address[identifier]:
            continue

        tick(provider)

    for server in _SERVER_CLIENT_IDS:
        if playback.get(f"{server}_host"):
            tick(server.title())

    profile["providers"] = [
        name
        for name in SetupProfileManager.SUPPORTED_PROVIDERS
        if name in providers
    ]

    if "stremio" in installed:
        choices = [
            choice
            for choice in STREMIO_EXTERNAL_PLAYER_CHOICES
            if choice in installed
        ]
        saved = str(playback.get("stremio_external_player") or "")

        if choices and saved not in choices:
            playback["stremio_external_player"] = choices[0]

    return profile


def _stremio_external_player_choices(profile):
    """The external players Stremio can hand off to, limited to ones on this
    PC. A saved choice that has since been uninstalled is not offered (test
    PC, 6 October 2026: MPC-HC stayed the only choice after it was removed).
    When none is installed the whole list is shown, so the menu is never
    empty."""

    show = _player_visibility(profile)

    return tuple(
        choice
        for choice in STREMIO_EXTERNAL_PLAYER_CHOICES
        if show.get(choice)
    ) or STREMIO_EXTERNAL_PLAYER_CHOICES


def _launch_nuvio():

    result = nuvio_controller.launch()

    if result.get("playback_capture_active"):
        result["message"] += (
            " Automatic cinema switching is available for streams "
            "played through StreamGaffer's Nuvio bridge."
        )

    return result


def _launch_mpc_hc():

    return mpc_hc_controller.launch()


def _launch_mpc_be():

    return mpc_be_controller.launch()


def _launch_jellyfin_media_player():

    return jellyfin_media_player.launch()


def _launch_emby_theater():

    return emby_theater.launch()


def _launch_plex():

    return plex_desktop.launch()


def _launch_vlc():

    return vlc_desktop.launch()


player_capability_registry = (
    PlayerCapabilityRegistry.for_controllers(
        stremio=lambda: stremio_controller,
        nuvio=lambda: nuvio_controller,
        mpc_hc=lambda: mpc_hc_controller,
        mpc_be=lambda: mpc_be_controller,
        jellyfin_media_player=lambda: jellyfin_media_player,
        emby_theater=lambda: emby_theater,
        plex_desktop=lambda: plex_desktop,
        vlc=lambda: vlc_desktop,
        launchers={
            "stremio": _launch_stremio,
            "nuvio": _launch_nuvio,
            "mpc-hc": _launch_mpc_hc,
            "mpc-be": _launch_mpc_be,
            "jellyfin-media-player": _launch_jellyfin_media_player,
            "emby-theater": _launch_emby_theater,
            "plex": _launch_plex,
            "vlc": _launch_vlc,
        },
        refresh=lambda: _detected_players(),
    )
)

onboarding_assistant = OnboardingAssistant(
    display=DisplayAdapter(
        selected_device_name,
        unavailable=selected_display_unavailable,
    ),
    audio_output=WindowsAudioOutput(),
    stremio=stremio_controller,
    nuvio=nuvio_controller,
    service_discovery=service_discovery,
    receiver_discovery=receiver_discovery,
    player_registry=player_capability_registry,
)


def _tmdb_setting_status():

    try:
        return {
            "configured": secure_settings_store.configured(
                SecureSettingsStore.TMDB_API_KEY
            ),
            "available": True,
            "message": None,
        }
    except SecureSettingsError as error:
        return {
            "configured": False,
            "available": False,
            "message": str(error),
        }


def _jellyfin_setting_status():

    try:
        return {
            "configured": secure_settings_store.configured(
                SecureSettingsStore.JELLYFIN_API_KEY
            ),
            "available": True,
            "message": None,
        }
    except SecureSettingsError as error:
        return {
            "configured": False,
            "available": False,
            "message": str(error),
        }


def _emby_setting_status():

    try:
        return {
            "configured": secure_settings_store.configured(
                SecureSettingsStore.EMBY_API_KEY
            ),
            "available": True,
            "message": None,
        }
    except SecureSettingsError as error:
        return {
            "configured": False,
            "available": False,
            "message": str(error),
        }


def _plex_setting_status():

    try:
        return {
            "configured": secure_settings_store.configured(
                SecureSettingsStore.PLEX_TOKEN
            ),
            "available": True,
            "message": None,
        }
    except SecureSettingsError as error:
        return {
            "configured": False,
            "available": False,
            "message": str(error),
        }


def _kodi_setting_status():

    try:
        return {
            "configured": secure_settings_store.configured(
                SecureSettingsStore.KODI_PASSWORD
            ),
            "available": True,
            "message": None,
        }
    except SecureSettingsError as error:
        return {
            "configured": False,
            "available": False,
            "message": str(error),
        }


def _vlc_setting_status():

    try:
        return {
            "configured": secure_settings_store.configured(
                SecureSettingsStore.VLC_PASSWORD
            ),
            "available": True,
            "message": None,
        }
    except SecureSettingsError as error:
        return {
            "configured": False,
            "available": False,
            "message": str(error),
        }


def _television_paired():

    try:
        return television_manager.paired()
    except SecureSettingsError:
        return False


def _playback_connection_states(profile=None):

    if profile is None:
        try:
            profile = setup_profile_manager.snapshot()
        except SetupProfileError:
            profile = None

    return connection_states(
        profile,
        secure_settings_store,
    )


def _setup_profile_status():

    try:
        profile = setup_profile_manager.snapshot()
        return {
            "available": True,
            "completed": setup_profile_manager.completed(),
            "service_count": len(profile["services"]),
            "provider_count": len(profile["providers"]),
            "message": None,
        }
    except SetupProfileError as error:
        return {
            "available": False,
            "completed": False,
            "service_count": 0,
            "provider_count": 0,
            "message": str(error),
        }


def _safe_available_displays():

    try:
        return display_registry.list_displays()
    except Exception:
        return []


def _suggested_player(profile, players):

    current_player = (
        profile["media"]["playback"].get("player", "")
        if profile
        else ""
    )
    known_names = {player["profile_name"] for player in players}

    if current_player in known_names:
        return current_player

    return next(
        (
            player["profile_name"]
            for player in players
            if player["available"]
        ),
        None,
    )


def _first_run_context(profile, profile_error, result=None):

    players = player_capability_registry.snapshot()

    return {
        "profile": profile,
        "profile_error": profile_error,
        "players": players,
        "suggested_player": _suggested_player(profile, players),
        "available_displays": _safe_available_displays(),
        "television_adapters": TelevisionManager.options(),
        "receiver_adapters": ReceiverManager.options(),
        # The saved profile always has SOME spatial_control value (the
        # data model itself defaults to "guided"), so a virgin profile
        # can't be told apart from one that explicitly chose Guided by
        # its stored value alone. This flag is that distinction: only a
        # profile someone has actually completed before carries a real,
        # deliberate choice worth respecting on a wizard re-run.
        "profile_completed": setup_profile_manager.completed(),
        "spatial_audio_setup": spatial_audio_controller.status(),
        "spatial_audio_tools_folders": (
            spatial_audio_controller.tools.folder_paths()
        ),
        "settings_management_token": settings_management_token,
        "local_network_address": local_network_address(),
        "result": result,
        **_player_detection_context(profile),
    }


def _nuvio_bridge_readiness(nuvio_status=None):

    try:
        enabled_providers = (
            setup_profile_manager.snapshot()[
                "providers"
            ]
        )
    except SetupProfileError:
        enabled_providers = []

    return nuvio_bridge.readiness(
        nuvio_status=(
            nuvio_status
            if nuvio_status is not None
            else nuvio_controller.status()
        ),
        enabled_providers=enabled_providers,
    )


def _dashboard_live_checks():

    services = service_status.get_all()

    healthy_count = sum(
        1
        for service in services
        if service["healthy"]
    )

    container_updates = (
        container_update_status.get_all()
    )

    update_count = sum(
        1
        for container in container_updates
        if container["update_available"] is True
    )

    configured_containers = {
        service.get("container")
        for service in services
        if service.get("container")
    }

    discovery_result = service_discovery.discover(
        configured_services=services
    )

    optional_services = [
        {
            "name": definition["name"],
            "slug": definition["slug"],
            "container": definition["container"],
        }
        for definition
        in optional_service_manager.optional_services.values()
        if (
            definition["container"]
            in configured_containers
        )
    ]

    return {
        "services": services,
        "healthy_count": healthy_count,
        "container_updates": container_updates,
        "update_count": update_count,
        "optional_services": optional_services,
        "discovered_services": (
            discovery_result["candidates"]
        ),
        "discovery_errors": (
            discovery_result["errors"]
        ),
    }


# Display order only, for the dashboard's "Launch a player" row - spreads
# the two long names (Jellyfin Media Player, Emby Theater) apart from each
# other so they don't both land in the same wrapped row and unbalance it.
# This never touches PlayerCapabilityRegistry's own order, which the
# mobile API and tray menu both depend on for their exact catalog shape.
_DASHBOARD_PLAYER_BUTTON_ORDER = (
    "stremio",
    "jellyfin-media-player",
    "nuvio",
    "emby-theater",
    "mpc-hc",
    "mpc-be",
    "plex",
    "vlc",
)


def _dashboard_player_button_order(player_capabilities):

    rank = {
        identifier: index
        for index, identifier in enumerate(
            _DASHBOARD_PLAYER_BUTTON_ORDER
        )
    }

    return sorted(
        player_capabilities,
        key=lambda player: rank.get(player["id"], len(rank)),
    )


def _dashboard_static_context():

    sessions = history_store.read(
        limit=15
    )

    update_status = request.args.get(
        "update_status"
    )

    update_message = request.args.get(
        "update_message"
    )

    update_player_id = request.args.get(
        "update_player_id"
    )

    player_capabilities = (
        player_capability_registry.snapshot()
    )
    players_by_id = {
        player["id"]: player
        for player in player_capabilities
    }

    update_result = None

    if update_status and update_message:

        update_result = {
            "status": update_status,
            "message": update_message,
        }

        if update_player_id in players_by_id:
            update_result["player_id"] = update_player_id

    stremio_status = players_by_id["stremio"]
    nuvio_status = players_by_id["nuvio"]
    nuvio_bridge_status = (
        _nuvio_bridge_readiness(nuvio_status)
    )

    return {
        "session_count": len(sessions),
        "container_update_token": (
            container_update_token
        ),
        "optional_service_token": (
            optional_service_token
        ),
        "service_registration_token": (
            service_registration_token
        ),
        "monitored_service_token": (
            monitored_service_token
        ),
        "update_result": update_result,
        "recovery_status": (
            display_recovery_status.get()
        ),
        "tmdb_setting": _tmdb_setting_status(),
        "setup_profile": _setup_profile_status(),
        "audio_guidance": _audio_guidance_snapshot(),
        "cinema_state": cinema_state_monitor.get(),
        "provider_failover": provider_failover_status.get(),
        "playback_analysis": playback_analysis_status.get(),
        "audio_guidance_token": audio_guidance_token,
        "service_control_token": service_control_token,
        "stremio_status": stremio_status,
        "nuvio_status": nuvio_status,
        "player_capabilities": player_capabilities,
        "player_capabilities_display": (
            _dashboard_player_button_order(player_capabilities)
        ),
        "recovery_status_token": recovery_status_token,
        "nuvio_bridge_status": nuvio_bridge_status,
        "cinema_checkup": cinema_checkup.latest(),
        "mobile_api_status": _mobile_api_status(),
        "local_network_address": local_network_address(),
        "settings_management_token": settings_management_token,
        "new_player_notices": _new_player_notices(),
        "outdated_players": [
            {"id": row["id"], "name": row["name"], "problem": row["problem"]}
            for row in _detected_players()
            if row.get("outdated")
        ],
        **_player_detection_context(),
    }


def _mobile_api_status():

    try:
        profile = setup_profile_manager.snapshot()
        enabled = bool(
            profile["media"]["playback"].get(
                "mobile_api_enabled",
                False,
            )
        )
    except Exception:
        enabled = False

    token = secure_settings_store.get(
        SecureSettingsStore.MOBILE_API_TOKEN
    )

    connected = bool(
        secure_settings_store.get(
            SecureSettingsStore.MOBILE_API_CONNECTED
        )
    )

    address = local_network_address()

    return {
        "enabled": enabled,
        "token": token,
        "connected": connected,
        "qr_data_uri": (
            _mobile_api_pairing_qr(address, token)
            if enabled and token and address and not connected
            else None
        ),
    }


def _mobile_api_pairing_qr(address, token):

    # A pairing QR carries nothing the plain-text address/token fields
    # next to it don't already show - same exposure, just faster to
    # get into a phone than typing a 43-character token by hand.
    # tls_port/tls_fingerprint are this PC's own encrypted-connection
    # details (see app/mobile_tls.py) - the app pins this exact
    # fingerprint from the moment it first pairs, rather than trusting
    # whatever certificate a later connection happens to present.
    certificate = MobileTlsCertificate(
        secure_settings=secure_settings_store
    )
    payload = json.dumps(
        {
            "address": f"{address}:8765",
            "token": token,
            "tls_port": MOBILE_TLS_PORT,
            "tls_fingerprint": certificate.fingerprint(),
        }
    )

    image = qrcode.make(payload)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    return "data:image/png;base64," + base64.b64encode(
        buffer.getvalue()
    ).decode("ascii")


# The token is meant to be scanned or copy-pasted (mobile_connect.html
# has Copy buttons for both), but a tester once had to read it off a
# screen and type it by hand - "O" and "0" cost several minutes of
# "wrong token" confusion. Excludes the letter/digit pairs people
# genuinely confuse (0/O, 1/l/I) rather than the full base64url
# alphabet; still well over 230 bits of entropy at this length, far
# more than a bearer token needs.
MOBILE_API_TOKEN_ALPHABET = (
    "23456789"
    "ABCDEFGHJKLMNPQRSTUVWXYZ"
    "abcdefghijkmnopqrstuvwxyz"
)
MOBILE_API_TOKEN_LENGTH = 40


def _generate_mobile_api_token():

    return "".join(
        secrets.choice(MOBILE_API_TOKEN_ALPHABET)
        for _ in range(MOBILE_API_TOKEN_LENGTH)
    )


def _ensure_mobile_api_token():

    # Auto-provisions a token the first time it's needed (the wizard's
    # own "Connect a mobile app" step never generates one) rather than
    # requiring a separate manual "Generate token" click in Operations
    # first. Regenerating an existing token remains a deliberate,
    # explicit action there.
    token = secure_settings_store.get(
        SecureSettingsStore.MOBILE_API_TOKEN
    )

    if not token:
        token = _generate_mobile_api_token()
        secure_settings_store.set(
            SecureSettingsStore.MOBILE_API_TOKEN,
            token,
        )

    return token


def _mobile_connect_pending():

    # True only while there's an actual reason to interrupt the
    # homepage with a "connect your phone" screen: the mobile app was
    # turned on, network access is on too (both required for it to
    # work at all), nothing has paired yet, and this PC's address can
    # actually be shown - otherwise the screen would have nothing
    # useful to offer and would just be a dead end.
    try:
        profile = setup_profile_manager.snapshot()
        playback = profile["media"]["playback"]
        enabled = bool(
            playback.get("mobile_api_enabled", False)
        ) and bool(
            playback.get("network_access_enabled", False)
        )
    except Exception:
        enabled = False

    if not enabled:
        return False

    connected = bool(
        secure_settings_store.get(
            SecureSettingsStore.MOBILE_API_CONNECTED
        )
    )

    return not connected and bool(local_network_address())


# Placeholder values for the live-check fields (service health, container
# updates, Docker discovery) that home_route skips computing synchronously.
# home.html fetches the real values from dashboard_status_route after first
# paint - see the settings.html Jellyfin/Emby check and the other
# /*/status routes below for the established pattern this follows.
_DASHBOARD_LIVE_CHECK_PLACEHOLDERS = {
    "services": [],
    "healthy_count": 0,
    "container_updates": [],
    "update_count": 0,
    "optional_services": [],
    "discovered_services": [],
    "discovery_errors": [],
}


def _dashboard_context():

    static_context = _dashboard_static_context()
    live_checks = _dashboard_live_checks()

    return {
        **static_context,
        **live_checks,
    }


def _dashboard_fast_context():

    static_context = _dashboard_static_context()

    context = {
        **static_context,
        **_DASHBOARD_LIVE_CHECK_PLACEHOLDERS,
    }

    # A cache peek, never a fresh run - so this stays cheap. Lets the
    # Diagnostics control show its real status immediately on most
    # visits instead of always flashing "Checking..." while the async
    # poll below resolves.
    cached_diagnostics = system_diagnostics.cached_snapshot()
    if cached_diagnostics is not None:
        context["diagnostics_status"] = cached_diagnostics["status"]
        context["diagnostics_healthy_count"] = (
            cached_diagnostics["counts"]["healthy"]
        )
        context["diagnostics_total_checks"] = len(
            cached_diagnostics["checks"]
        )

    return context


@home.get("/")
def home_route():

    if not setup_profile_manager.completed():
        return redirect(url_for("home.first_run_route"))

    if (
        request.args.get("skip_mobile_connect") != "1"
        and _mobile_connect_pending()
    ):
        address = local_network_address()
        token = _ensure_mobile_api_token()

        return render_template(
            "mobile_connect.html",
            local_network_address=address,
            mobile_api_token=token,
            qr_data_uri=_mobile_api_pairing_qr(address, token),
        )

    return render_template(
        "home.html",
        **_dashboard_fast_context(),
    )


@home.get("/dashboard/status")
def dashboard_status_route():

    live_checks = _dashboard_live_checks()

    diagnostics_snapshot = system_diagnostics.run(
        services=live_checks["services"]
    )

    response = make_response(
        {
            "healthy_count": live_checks["healthy_count"],
            "service_count": len(
                live_checks["services"]
            ),
            "update_count": live_checks["update_count"],
            "discovered_service_count": len(
                live_checks["discovered_services"]
            ),
            "discovery_errors": (
                live_checks["discovery_errors"]
            ),
            "diagnostics_status": (
                diagnostics_snapshot["status"]
            ),
            "diagnostics_healthy_count": (
                diagnostics_snapshot["counts"]["healthy"]
            ),
            "diagnostics_total_checks": len(
                diagnostics_snapshot["checks"]
            ),
        }
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/players/status")
def players_status_route():

    response = make_response(
        {
            "player_capabilities": (
                player_capability_registry.public_catalog()
            ),
        }
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/operations")
def operations_route():

    return render_template(
        "operations.html",
        **_dashboard_context(),
    )


def _audio_guidance_snapshot():
    # The live panel's data, plus whether its "different track?" buttons
    # can work: only while StreamGaffer switches Windows spatial sound by
    # itself (Automatic mode).
    snapshot = audio_guidance_status.get()

    try:
        snapshot["override_available"] = (
            spatial_audio_controller.mode()
            == spatial_audio_controller.AUTOMATIC
        )
    except Exception:
        snapshot["override_available"] = False

    return snapshot


@home.get("/audio-guidance/status")
def audio_guidance_status_route():

    response = make_response(
        _audio_guidance_snapshot()
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/setup/spatial-audio/tools-status")
def spatial_audio_tools_status_route():

    # Read-only, no token needed: lets the Setup page and first-run
    # wizard re-check the two NirSoft tools after the user has
    # extracted them, without a full page reload.
    response = make_response(
        {
            "available": spatial_audio_controller.tools.available(),
        }
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/operations/mobile-api/status")
def mobile_api_connection_status_route():

    # Read-only, no token needed - Operations polls this so the panel
    # can show "Connected" (and hide the QR/token) as soon as a real
    # app pairs, without the page needing a manual reload. Deliberately
    # returns only the connected flag, never the token itself.
    response = make_response(
        {
            "connected": _mobile_api_status()["connected"],
        }
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/cinema-state/status")
def cinema_state_status_route():

    response = make_response(
        cinema_state_monitor.get()
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/provider-failover/status")
def provider_failover_status_route():

    response = make_response(
        provider_failover_status.get()
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/playback-analysis/status")
def playback_analysis_status_route():

    response = make_response(
        playback_analysis_status.get()
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@home.get("/aiostreams-template/status")
def aiostreams_template_status_route():

    # Deliberately not part of _dashboard_context(), which already runs
    # several seconds of blocking service/update/discovery checks on
    # every homepage and Operations load - a template check (its own
    # GitHub fetch, cached for an hour) has no business making that
    # worse. Home and Operations fetch this separately, after the page
    # has already rendered.
    service = service_status.get("aiostreams")

    if service is None:
        response = make_response(
            {
                "available": False,
                "linked": False,
                "update_available": False,
                "message": "AIOStreams is not configured.",
            }
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    status = aiostreams_template_updates.status(
        service["url"]
    )
    status["available"] = True

    response = make_response(status)
    response.headers["Cache-Control"] = "no-store"

    return response


@home.post("/audio-guidance/override")
def audio_guidance_override_route():
    # "I am playing a different audio track than StreamGaffer can see":
    # sets Windows' Spatial sound to the format the user picked. The normal
    # end-of-film restore puts Windows back to how it was.

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        audio_guidance_token,
    ):

        abort(403)

    choice = request.form.get("format", "")

    def done(ok, message):

        return redirect(
            url_for(
                "home.home_route",
                update_status="updated" if ok else "failed",
                update_message=message,
            )
        )

    if not audio_guidance_status.get().get("active"):

        return done(
            False,
            "No film is playing, so there is no audio format to change.",
        )

    result = spatial_audio_controller.override(choice)

    if not result.get("ok"):

        return done(False, result.get("message") or "The change failed.")

    if choice == "Off":
        audio_guidance_status.clear_override()
    else:
        audio_guidance_status.set_override(choice)

    try:
        cinema_state_monitor.update_intent(audio=result)
    except Exception:
        pass

    refreshing = False

    if result.get("status") in {"switched", "restored"}:
        try:
            refreshing = cinema_state_monitor.refresh_hdmi_link()
        except Exception:
            pass

    return done(
        True,
        f"{result.get('message')} "
        + (
            "The HDMI link is being refreshed so the receiver picks it "
            "up; the screen may blink for a second. "
            if refreshing
            else ""
        )
        + "StreamGaffer will put Windows back to how it was when the film "
        "stops.",
    )


@home.post("/audio-guidance/open-settings")
def audio_guidance_settings_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        audio_guidance_token,
    ):

        abort(403)

    guidance = audio_guidance_status.get()
    result = windows_sound_settings.open(
        output_name=guidance.get("output_name"),
        recommendation=guidance.get("guided_recommendation"),
    )

    return redirect(
        url_for(
            "home.home_route",
            update_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            update_message=result["message"],
        )
    )


@home.post("/recovery-status/acknowledge")
def recovery_status_acknowledge_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        recovery_status_token,
    ):

        abort(403)

    display_recovery_status.clear()

    return redirect(url_for("home.home_route"))


@home.get("/settings")
def settings_route():

    result = None
    result_status = request.args.get(
        "settings_status"
    )
    result_message = request.args.get(
        "settings_message"
    )

    if result_status and result_message:
        result = {
            "status": result_status,
            "message": result_message,
        }

    settings_status = {
        "jellyfin": _jellyfin_setting_status(),
        "emby": _emby_setting_status(),
        "plex": _plex_setting_status(),
        "kodi": _kodi_setting_status(),
        "vlc": _vlc_setting_status(),
    }

    try:
        current_profile = setup_profile_manager.snapshot()
    except SetupProfileError:
        current_profile = None

    visible = _player_visibility(current_profile)
    # A box for a server's or player's key shows when that server or player
    # is here or set up, or a key is already saved. Everything else stays
    # out of sight (test PC, 6 October: five unused boxes on Settings).
    playback_saved = (
        (current_profile or {}).get("media", {}).get("playback", {})
    )
    settings_show = {
        name: bool(
            visible.get("kodi_card" if name == "kodi" else name)
            or (
                status.get("configured")
                # A saved key keeps a box on show. Kodi and VLC on this PC
                # are the exception: once the program is gone the key can
                # do nothing.
                and (
                    name not in _PLAYER_HOST_FIELDS
                    or _player_is_remote(playback_saved, name)
                )
            )
        )
        for name, status in settings_status.items()
    }

    response = make_response(
        render_template(
            "settings.html",
            settings_show=settings_show,
            settings_hidden_count=sum(
                1 for shown in settings_show.values() if not shown
            ),
            tmdb_setting=_tmdb_setting_status(),
            jellyfin_setting=settings_status["jellyfin"],
            emby_setting=settings_status["emby"],
            plex_setting=settings_status["plex"],
            kodi_setting=settings_status["kodi"],
            vlc_setting=settings_status["vlc"],
            setup_profile=_setup_profile_status(),
            settings_management_token=(
                settings_management_token
            ),
            monitored_service_token=(
                monitored_service_token
            ),
            playback_connections=(
                _playback_connection_states()
            ),
            result=result,
        )
    )
    response.headers["Cache-Control"] = (
        "no-store, max-age=0"
    )
    response.headers["Pragma"] = "no-cache"

    return response


@home.get("/first-run")
def first_run_route():

    try:
        current_profile = setup_profile_manager.snapshot()
        profile_error = None
    except SetupProfileError as error:
        current_profile = None
        profile_error = str(error)

    return render_template(
        "first_run.html",
        **_first_run_context(current_profile, profile_error),
    )


@home.post("/first-run/finish")
def first_run_finish_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        current = setup_profile_manager.snapshot()
    except SetupProfileError as error:
        return render_template(
            "first_run.html",
            **_first_run_context(None, str(error)),
        )

    player = request.form.get("player", "").strip()

    if player:
        current["media"]["playback"]["player"] = player

    for field in (
        "jellyfin_host",
        "jellyfin_device_name",
        "emby_host",
        "emby_device_name",
        "emby_display_control",
        "plex_host",
        "plex_device_name",
        "kodi_host",
        "kodi_username",
        "mpv_ipc",
        "vlc_host",
        "mpc_hc_port",
        "mpc_be_port",
    ):
        value = request.form.get(field)

        if value is not None:
            current["media"]["playback"][field] = value

    if "stremio_external_player" in request.form:
        current["media"]["playback"]["stremio_external_player"] = (
            _validated_stremio_external_player(
                request.form.get("stremio_external_player")
            )
        )

    current["media"]["playback"][
        "mpc_hc_display_refresh_managed"
    ] = (
        request.form.get("mpc_hc_display_refresh_managed")
        == "on"
    )
    current["media"]["playback"][
        "mpc_hc_audio_passthrough"
    ] = (
        request.form.get("mpc_hc_audio_passthrough")
        == "on"
    )
    current["media"]["playback"][
        "mpc_be_display_refresh_managed"
    ] = (
        request.form.get("mpc_be_display_refresh_managed")
        == "on"
    )
    current["media"]["playback"][
        "mpc_be_audio_passthrough"
    ] = (
        request.form.get("mpc_be_audio_passthrough")
        == "on"
    )
    current["media"]["playback"][
        "potplayer_display_refresh_managed"
    ] = (
        request.form.get("potplayer_display_refresh_managed")
        == "on"
    )
    current["media"]["playback"][
        "potplayer_audio_passthrough"
    ] = (
        request.form.get("potplayer_audio_passthrough")
        == "on"
    )

    monitor_id = request.form.get("monitor_id", "").strip()

    if monitor_id:
        try:
            chosen = display_registry.find_by_monitor_id(monitor_id)
        except Exception:
            chosen = None

        if (
            chosen is None
            or not chosen.width
            or not chosen.height
            or not chosen.refresh
        ):
            return render_template(
                "first_run.html",
                **_first_run_context(
                    current,
                    (
                        "StreamGaffer cannot safely target that screen. "
                        "If Windows is duplicating it onto another monitor, "
                        "choose Extend in Windows Display settings and try again."
                    ),
                ),
            )

        current["media"]["display"]["name"] = (
            chosen.friendly_name
        )
        current["media"]["display"]["monitor_id"] = (
            chosen.monitor_id
        )
        current["media"]["display"]["resolution"] = (
            f"{chosen.width}x{chosen.height}"
        )
        current["media"]["display"]["desktop_refresh_rate"] = (
            chosen.refresh
        )
        # The wizard doesn't manage saved display profiles - clear
        # any active one so a different live selection here can't
        # collide with _media()'s active-profile-must-match check.
        current["media"]["active_display_profile_id"] = ""

    current["media"]["display"]["hdr"] = (
        request.form.get("hdr") == "on"
    )
    current["media"]["display"]["television_adapter"] = (
        request.form.get("television_adapter", "none")
    )
    current["media"]["display"]["television_host"] = (
        request.form.get("television_host", "")
    )
    current["media"]["audio"]["receiver_adapter"] = (
        request.form.get("receiver_adapter", "none")
    )
    current["media"]["audio"]["receiver_host"] = (
        request.form.get("receiver_host", "")
    )
    current["media"]["audio"]["receiver_input"] = (
        request.form.get("receiver_input", "")
    )
    current["media"]["audio"]["receiver"] = (
        request.form.get("receiver", "")
    )
    current["media"]["audio"]["receiver_control"] = (
        request.form.get("receiver_control", "observe")
    )
    current["media"]["audio"]["receiver_power_control"] = (
        request.form.get("receiver_power_control") == "on"
    )
    current["media"]["audio"]["receiver_input_control"] = (
        request.form.get("receiver_input_control") == "on"
    )
    current["media"]["audio"]["receiver_unmute_control"] = (
        request.form.get("receiver_unmute_control") == "on"
    )
    current["media"]["audio"]["spatial_control"] = (
        request.form.get("spatial_control", "guided")
    )
    was_network = bool(
        current["media"]["playback"].get("network_access_enabled", False)
    )
    was_mobile = bool(
        current["media"]["playback"].get("mobile_api_enabled", False)
    )
    current["media"]["playback"]["network_access_enabled"] = (
        request.form.get("network_access_enabled") == "on"
    )
    current["media"]["playback"]["mobile_api_enabled"] = (
        request.form.get("mobile_api_enabled") == "on"
    )
    # Both are read once, when StreamGaffer starts: network access decides
    # which addresses the dashboard listens on, and the phone's encrypted
    # port only starts when both are on. So turning either on in the wizard
    # means nothing reaches the phone until StreamGaffer restarts.
    now_network = current["media"]["playback"]["network_access_enabled"]
    now_mobile = current["media"]["playback"]["mobile_api_enabled"]
    restart_needed = now_network and (
        not was_network or (now_mobile and not was_mobile)
    )

    providers_before = list(current.get("providers", []))
    _apply_installed_player_defaults(current)
    # Players ticked for monitoring only start being watched once
    # StreamGaffer restarts, so that needs the same restart offer.
    if list(current.get("providers", [])) != providers_before:
        restart_needed = True

    try:
        setup_profile_manager.save(current, mark_complete=True)
        service_status.reload()
    except SetupProfileError as error:
        return render_template(
            "first_run.html",
            **_first_run_context(current, str(error)),
        )

    television_result = None

    if current["media"]["display"]["television_adapter"] != "none":
        configured_adapter = television_manager.configured()
        configured_adapter_name = (
            configured_adapter.adapter_name
            if configured_adapter is not None
            else "television"
        )

        # Android TV (and anything else needing a typed code) cannot be
        # paired with a single call the way LG/Samsung can - calling
        # pair() on one of these always fails immediately, so it never
        # belongs here. Worse, this television is very often the same
        # screen the wizard itself is displayed on, and the moment the
        # television shows its own on-screen pairing code it takes over
        # that whole screen - the wizard window (and Setup, and anything
        # else on this PC) becomes invisible for as long as that pairing
        # request is open. A code box on THIS page would be unreachable
        # exactly when it's needed, so this only starts the pairing and
        # points at Setup (which shows the same box, reachable from any
        # other device) instead of trying to collect the code here.
        if television_manager.pairing_requires_code():
            try:
                name, _mac = television_manager.start_pairing()
                television_result = {
                    "status": "pairing_code",
                    "tv_name": configured_adapter_name,
                    "message": (
                        f"Watch {name or 'the television'}'s own screen "
                        "for a pairing code."
                    ),
                }
            except (
                TelevisionPairingError,
                SecureSettingsError,
            ) as error:
                television_result = {
                    "status": "failed",
                    "tv_name": configured_adapter_name,
                    "message": str(error),
                }
        else:
            try:
                television_manager.pair()
                television_result = {
                    "status": "paired",
                    "tv_name": configured_adapter_name,
                    "message": (
                        f"The {configured_adapter_name} television "
                        "approved StreamGaffer's read-only monitor. "
                        "StreamGaffer cannot change its power, input or "
                        "picture settings."
                    ),
                }
            except (
                TelevisionPairingError,
                SecureSettingsError,
            ) as error:
                television_result = {
                    "status": "failed",
                    "tv_name": configured_adapter_name,
                    "message": str(error),
                }

    receiver_result = None

    if current["media"]["audio"]["receiver_adapter"] != "none":
        observed = receiver_manager.observe()

        if not observed:
            receiver_result = {"status": "skipped"}
        elif observed.get("available"):
            receiver_result = {
                "status": "connected",
                "data": observed,
            }
        else:
            receiver_result = {
                "status": "failed",
                "message": observed.get("error"),
            }

    return render_template(
        "first_run.html",
        **_first_run_context(
            current,
            None,
            result={
                "television": television_result,
                "receiver": receiver_result,
                "restart_needed": restart_needed,
            },
        ),
    )


@home.post("/first-run/skip")
def first_run_skip_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        setup_profile_manager.save(
            setup_profile_manager.snapshot(),
            mark_complete=True,
        )
        service_status.reload()
    except SetupProfileError:
        pass

    return redirect(url_for("home.home_route"))


@home.post("/settings/first-run/rerun")
def first_run_rerun_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    setup_profile_manager.mark_incomplete()

    return redirect(url_for("home.first_run_route"))


def _render_setup_page(
    load_profile,
    result_status,
    result_message,
    find_receiver,
    result_section=None,
):
    # Shared by the GET route and by setup_save_route's failure path, so
    # a validation error on save can re-render with everything the user
    # just typed (via load_profile returning the attempted profile)
    # instead of silently falling back to the last-saved one.

    result = None

    if result_status and result_message:
        result = {
            "status": result_status,
            "message": result_message,
            "section": result_section,
        }

    try:
        current_profile = load_profile()
        onboarding = onboarding_assistant.snapshot(
            current_profile,
            completed=setup_profile_manager.completed(),
            playback_active=bool(
                audio_guidance_status.get().get("active")
            ),
            force_receiver_discovery=find_receiver,
        )
        profile = onboarding["profile"]
        profile_error = None
    except (SetupProfileError, OnboardingError) as error:
        profile = None
        onboarding = None
        profile_error = str(error)

    try:
        receiver_share_snippet = (
            setup_profile_manager.receiver_share_snippet()
        )
    except SetupProfileError:
        # No receiver configured yet - nothing to share, not an error
        # worth surfacing on a page that's mostly about other things.
        receiver_share_snippet = None

    player_share_snippets = {
        player_key: setup_profile_manager.player_share_snippet(
            player_key
        )
        for player_key in (
            setup_profile_manager.PLAYER_SHAREABLE_KEYS
        )
    }

    detected_display = (
        onboarding["display"]
        if onboarding
        and onboarding["display"]["available"]
        else None
    )

    try:
        available_displays = display_registry.list_displays()
    except Exception:
        available_displays = []

    available_monitor_ids = {
        display.monitor_id
        for display in available_displays
        if display.monitor_id
    }
    unavailable_saved_displays = []
    saved_monitor_ids = set()

    if profile:
        saved_displays = [
            profile["media"]["display"],
            *profile["media"].get("display_profiles", []),
        ]

        for saved_display in saved_displays:
            monitor_id = saved_display.get("monitor_id", "")

            if (
                not monitor_id
                or monitor_id in available_monitor_ids
                or monitor_id in saved_monitor_ids
            ):
                continue

            saved_monitor_ids.add(monitor_id)
            unavailable_saved_displays.append(
                {
                    "monitor_id": monitor_id,
                    "name": saved_display.get(
                        "name",
                        "Saved display",
                    ),
                }
            )

    response = make_response(
        render_template(
            "setup.html",
            profile=profile,
            profile_error=profile_error,
            onboarding=onboarding,
            local_network_address=local_network_address(),
            detected_display=detected_display,
            available_displays=available_displays,
            unavailable_saved_displays=(
                unavailable_saved_displays
            ),
            supported_providers=(
                setup_profile_manager.SUPPORTED_PROVIDERS
            ),
            playback_monitor_labels=PLAYBACK_MONITOR_LABELS,
            playback_applications=(
                player_capability_registry.profile_names()
            ),
            receiver_adapters=ReceiverManager.options(),
            television_adapters=TelevisionManager.options(),
            television_paired=_television_paired(),
            television_pairing_code_pending=(
                result_status == "pairing_code"
                or television_manager.pairing_pending()
            ),
            television_pairing_requires_code=(
                television_manager.pairing_requires_code()
            ),
            television_pairing_access_token=(
                television_manager.access_token()
            ),
            television_pairing_access_seconds_remaining=(
                television_manager.access_token_seconds_remaining()
            ),
            receiver_share_snippet=receiver_share_snippet,
            player_share_snippets=player_share_snippets,
            player_share_display_names=(
                setup_profile_manager.PLAYER_DISPLAY_NAMES
            ),
            spatial_audio_setup=spatial_audio_controller.status(),
            spatial_audio_tools_folders=(
                spatial_audio_controller.tools.folder_paths()
            ),
            settings_management_token=(
                settings_management_token
            ),
            monitored_service_token=(
                monitored_service_token
            ),
            playback_connections=(
                _playback_connection_states(profile)
            ),
            service_slug=service_slug,
            mpv_bridge_needs_setup=(
                shared_elevated_bridge().needs_setup()
            ),
            stremio_external_player_choices=(
                _stremio_external_player_choices(profile)
            ),
            result=result,
            **_player_detection_context(profile),
        )
    )
    response.headers["Cache-Control"] = (
        "no-store, max-age=0"
    )

    return response


@home.get("/setup")
def setup_route():

    return _render_setup_page(
        setup_profile_manager.snapshot,
        request.args.get("setup_status"),
        request.args.get("setup_message"),
        request.args.get("find_receiver") == "1",
        result_section=request.args.get("setup_section"),
    )


@home.post("/setup/tools-folder/open")
def setup_tools_folder_open_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    result = spatial_audio_controller.tools.open_tools_folder()

    return redirect(
        url_for(
            "home.setup_route",
            setup_status="opened" if result["ok"] else "failed",
            setup_message=result["message"],
        )
    )


@home.post("/setup/mpv-bridge/enable")
def setup_mpv_bridge_enable_route():
    # The one explicit, explained action that may trigger Stremio/mpv
    # detection's first-ever Windows permission prompt - see
    # app/mpv_helper_protection.py and ElevatedMpvBridge.setup_now() for
    # why this must never happen silently in the background instead.

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    bridge = shared_elevated_bridge()
    started = bridge.setup_now()

    if started:
        status, message = "opened", (
            "Permission granted. Stremio/mpv detection is turned on."
        )
    elif bridge.needs_setup():
        # setup_now() itself only returns False for a declined prompt,
        # an already-running helper, or a just-failed attempt still in
        # its short retry cooldown - not distinguishable from here
        # without reaching into the bridge's own private state, so this
        # stays honestly general rather than guessing which one it was.
        status, message = "failed", (
            "That didn't complete - the Windows permission prompt may "
            "have been declined, or it needs a moment before trying "
            "again. Nothing else was changed."
        )
    else:
        status, message = "current", (
            "Stremio/mpv detection is already turned on."
        )

    return redirect(
        url_for(
            "home.setup_route",
            setup_status=status,
            setup_message=message,
            setup_section="mpv-bridge",
        )
    )


@home.post("/setup/stremio-player/choose-windows-association")
def setup_stremio_player_windows_association_route():
    # Opens Windows' own "Open with" dialog for a .m3u file - see
    # app/windows_file_associations.py's docstring for why this is the
    # only honest, reliably-working way to let someone pick a
    # different player for Stremio's handoff. StreamGaffer never
    # writes the file-association registry itself.

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        open_m3u_player_picker(local_configuration.user_data_root)
    except FileAssociationPickerError as error:
        status, message = "failed", str(error)
    else:
        status, message = "opened", (
            "Windows' own \"Open with\" dialog should now be open for "
            ".m3u files. Choose a player there and tick \"Always use "
            "this app\", then set the same player above and save."
        )

    return redirect(
        url_for(
            "home.setup_route",
            setup_status=status,
            setup_message=message,
            setup_section="Player connection settings",
        )
    )


@home.post("/setup/save")
def setup_save_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    profile = None

    try:
        current = setup_profile_manager.snapshot()

        if request.form.get("setup_action") == "delete_display_profile":
            selected_profile_id = request.form.get(
                "display_profile_id",
                "",
            )
            active_profile_id = current["media"].get(
                "active_display_profile_id",
                "",
            )

            if not selected_profile_id:
                raise SetupProfileError(
                    "Choose a saved display profile to delete.",
                    section="Display",
                )

            if selected_profile_id == active_profile_id:
                raise SetupProfileError(
                    "Choose and save another display profile before deleting the active one.",
                    section="Display",
                )

            profiles = current["media"].get(
                "display_profiles",
                [],
            )
            remaining_profiles = [
                profile
                for profile in profiles
                if profile.get("id") != selected_profile_id
            ]

            if len(remaining_profiles) == len(profiles):
                raise SetupProfileError(
                    "The selected display profile could not be found.",
                    section="Display",
                )

            current["media"]["display_profiles"] = (
                remaining_profiles
            )
            setup_profile_manager.save(current)
            service_status.reload()

            return redirect(
                url_for(
                    "home.setup_route",
                    setup_status="updated",
                    setup_message=(
                        "The saved display profile was deleted. "
                        "StreamGaffer kept a backup of the previous setup."
                    ),
                )
            )

        services = current["services"]
        requested_monitor_id = request.form.get(
            "monitor_id",
            "",
        ).strip()

        # Validation is deferred until after `profile` below is fully
        # built (see the two checks right before save()), so a failure
        # still leaves a complete, form-derived profile to re-render the
        # page with - instead of losing everything the user just typed.
        display_is_ambiguous = False

        if requested_monitor_id:
            try:
                matching_displays = [
                    candidate
                    for candidate in display_registry.list_displays()
                    if candidate.monitor_id == requested_monitor_id
                ]
            except Exception:
                matching_displays = []

            display_is_ambiguous = any(
                getattr(candidate, "ambiguous", False)
                for candidate in matching_displays
            )

        display = {
            "name": request.form.get(
                "display_name",
                "",
            ),
            "resolution": request.form.get(
                "resolution",
                "",
            ),
            "desktop_refresh_rate": request.form.get(
                "desktop_refresh_rate",
                "",
            ),
            "hdr": (
                request.form.get("hdr") == "on"
            ),
            "television_adapter": request.form.get(
                "television_adapter",
                "none",
            ),
            "television_host": request.form.get(
                "television_host",
                "",
            ),
            "monitor_id": requested_monitor_id,
        }
        display_profiles = list(
            current["media"].get("display_profiles", [])
        )
        selected_profile_id = request.form.get(
            "display_profile_id",
            "",
        ).strip()
        display_profile_not_found = False

        if selected_profile_id:
            matching_profiles = [
                saved
                for saved in display_profiles
                if saved.get("id") == selected_profile_id
            ]

            if len(matching_profiles) != 1:
                display_profile_not_found = True

            display_profiles = [
                (
                    {"id": selected_profile_id, **display}
                    if saved.get("id") == selected_profile_id
                    else saved
                )
                for saved in display_profiles
            ]
        else:
            existing_ids = {
                saved.get("id")
                for saved in display_profiles
            }

            while True:
                selected_profile_id = (
                    "display-" + secrets.token_hex(8)
                )

                if selected_profile_id not in existing_ids:
                    break

            display_profiles.append(
                {"id": selected_profile_id, **display}
            )

        profile = {
            "version": setup_profile_manager.VERSION,
            "media": {
                "display": display,
                "display_profiles": display_profiles,
                "active_display_profile_id": selected_profile_id,
                "audio": {
                    "receiver": request.form.get(
                        "receiver",
                        "",
                    ),
                    # Audio format follows the playing content.  The
                    # profile must not imply that StreamGaffer forces a codec.
                    "preferred_format": "Automatic",
                    "receiver_adapter": request.form.get(
                        "receiver_adapter",
                        "none",
                    ),
                    "receiver_host": request.form.get(
                        "receiver_host",
                        "",
                    ),
                    "spatial_control": request.form.get(
                        "spatial_control",
                        "guided",
                    ),
                    "receiver_control": request.form.get(
                        "receiver_control",
                        "observe",
                    ),
                    "receiver_power_control": (
                        request.form.get(
                            "receiver_power_control"
                        )
                        == "on"
                    ),
                    "receiver_input_control": (
                        request.form.get(
                            "receiver_input_control"
                        )
                        == "on"
                    ),
                    "receiver_input": request.form.get(
                        "receiver_input",
                        "",
                    ),
                    "receiver_unmute_control": (
                        request.form.get(
                            "receiver_unmute_control"
                        )
                        == "on"
                    ),
                },
                "playback": {
                    "player": request.form.get(
                        "player",
                        "",
                    ),
                    "restore_desktop_after_playback": (
                        request.form.get(
                            "restore_desktop"
                        )
                        == "on"
                    ),
                    "network_access_enabled": (
                        request.form.get(
                            "network_access_enabled"
                        )
                        == "on"
                    ),
                    "mobile_api_enabled": (
                        request.form.get(
                            "mobile_api_enabled"
                        )
                        == "on"
                    ),
                    "mobile_remote_control_enabled": (
                        request.form.get(
                            "mobile_remote_control_enabled"
                        )
                        == "on"
                    ),
                    "nuvio_audio_keepalive_enabled": (
                        request.form.get(
                            "nuvio_audio_keepalive_enabled"
                        )
                        == "on"
                    ),
                    "state_healing_enabled": (
                        request.form.get(
                            "state_healing_enabled"
                        )
                        == "on"
                    ),
                    **{
                        field: request.form.get(
                            field,
                            current["media"]["playback"].get(
                                field, default
                            ),
                        )
                        for field, (_label, default, _maximum)
                        in STOP_GRACE_FIELDS.items()
                    },
                    "jellyfin_host": request.form.get(
                        "jellyfin_host",
                        "",
                    ),
                    "jellyfin_device_name": request.form.get(
                        "jellyfin_device_name",
                        "",
                    ),
                    "emby_host": request.form.get(
                        "emby_host",
                        "",
                    ),
                    "emby_device_name": request.form.get(
                        "emby_device_name",
                        "",
                    ),
                    "emby_display_control": request.form.get(
                        "emby_display_control",
                        "streamgaffer",
                    ),
                    "plex_host": request.form.get(
                        "plex_host",
                        "",
                    ),
                    "plex_device_name": request.form.get(
                        "plex_device_name",
                        "",
                    ),
                    "kodi_host": request.form.get(
                        "kodi_host",
                        "",
                    ),
                    "kodi_username": request.form.get(
                        "kodi_username",
                        "",
                    ),
                    "mpv_ipc": request.form.get(
                        "mpv_ipc",
                        "",
                    ),
                    "stremio_external_player": (
                        _validated_stremio_external_player(
                            request.form.get(
                                "stremio_external_player"
                            )
                        )
                    ),
                    "vlc_host": request.form.get(
                        "vlc_host",
                        "",
                    ),
                    "mpc_hc_port": request.form.get(
                        "mpc_hc_port",
                        "13579",
                    ),
                    "mpc_hc_display_refresh_managed": (
                        request.form.get(
                            "mpc_hc_display_refresh_managed"
                        )
                        == "on"
                    ),
                    "mpc_hc_audio_passthrough": (
                        request.form.get(
                            "mpc_hc_audio_passthrough"
                        )
                        == "on"
                    ),
                    "mpc_be_port": request.form.get(
                        "mpc_be_port",
                        "13579",
                    ),
                    "mpc_be_display_refresh_managed": (
                        request.form.get(
                            "mpc_be_display_refresh_managed"
                        )
                        == "on"
                    ),
                    "mpc_be_audio_passthrough": (
                        request.form.get(
                            "mpc_be_audio_passthrough"
                        )
                        == "on"
                    ),
                    "potplayer_display_refresh_managed": (
                        request.form.get(
                            "potplayer_display_refresh_managed"
                        )
                        == "on"
                    ),
                    "potplayer_audio_passthrough": (
                        request.form.get(
                            "potplayer_audio_passthrough"
                        )
                        == "on"
                    ),
                },
            },
            "services": services,
            "providers": request.form.getlist(
                "providers"
            ),
            "provider_failover": {
                "enabled": (
                    request.form.get(
                        "provider_failover_enabled"
                    )
                    == "on"
                ),
                "preferred": request.form.get(
                    "preferred_provider",
                    "",
                ),
                "backup": request.form.get(
                    "backup_provider",
                    "",
                ),
            },
        }

        if display_is_ambiguous:
            raise SetupProfileError(
                "Windows is duplicating that screen onto another monitor. "
                "Choose Extend in Windows Display settings before saving "
                "it as the cinema screen.",
                section="Display",
            )

        if display_profile_not_found:
            raise SetupProfileError(
                "The selected display profile could not be found.",
                section="Display",
            )

        setup_profile_manager.save(profile)
        service_status.reload()
        status = "updated"
        section = None
        message = (
            "The local StreamGaffer profile was saved. Restart StreamGaffer "
            "before the next playback session."
        )
    except (SetupProfileError, OnboardingError) as error:
        if profile is not None:
            # The full form was parsed successfully before this
            # validation check failed - re-render with everything the
            # user just typed instead of losing it all.
            return _render_setup_page(
                lambda: profile,
                "failed",
                str(error),
                find_receiver=False,
                result_section=getattr(error, "section", None),
            )

        status = "failed"
        message = str(error)
        section = getattr(error, "section", None)

    redirect_args = {
        "setup_status": status,
        "setup_message": message,
    }

    if status == "failed" and section:
        redirect_args["setup_section"] = section

    return redirect(
        url_for(
            "home.setup_route",
            **redirect_args,
        )
    )


@home.get("/setup/server-address-check")
def server_address_check_route():

    # Read-only. Asks each saved Jellyfin/Emby address which server
    # really answers, so a swapped address (both default to port 8096)
    # is named in plain words. Run by the page after it has loaded, so
    # a slow or absent server never delays Setup or Settings.
    _require_loopback_request()

    response = jsonify(
        saved_address_notes(
            {
                "jellyfin": ("Jellyfin", JellyfinController()),
                "emby": ("Emby", EmbyController()),
            }
        )
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/setup/receiver-input-check")
def receiver_input_check_route():

    # Changes nothing on the receiver, but it does open a connection
    # to the typed address, so it needs the Setup page's token like
    # the other Setup actions - otherwise any web page could make the
    # browser trigger that probe (a POST also keeps it out of reach of
    # a plain <img> tag). Asks the receiver, live, which input it's
    # currently on - typed adapter/host values from the form itself,
    # not the saved profile, so this works before the user has saved
    # anything. If the PC is already the thing showing on screen right
    # now (the normal case while running Setup), that's almost always
    # the right cinema input, saving a trip to the receiver's own
    # remote/display.
    _require_loopback_request()

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        adapter_id, host = ReceiverManager.validate_configuration(
            request.form.get("receiver_adapter"),
            request.form.get("receiver_host"),
        )

        if adapter_id == "none":
            raise ReceiverConfigurationError(
                "Choose a receiver family and address first."
            )

        adapter = receiver_manager.adapter(adapter_id, host)
        status = adapter.status()

    except (
        ReceiverConfigurationError,
        ReceiverUnavailableError,
    ) as error:
        result = {"error": str(error)}
    else:
        if status.selected_input:
            result = {"selected_input": status.selected_input}
        else:
            result = {
                "error": (
                    "The receiver didn't report which input is active."
                )
            }

    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/setup/audio-output-check")
def audio_output_check_route():

    # Read-only. Reads Windows' own currently-active default audio
    # output device name, so the Receiver/output field (which must
    # match that name exactly) can be filled in rather than typed by
    # hand - this is the single most error-prone field in Setup since
    # a nickname or a close-but-wrong name silently fails to switch.
    _require_loopback_request()

    try:
        endpoint = WindowsAudioOutput().default_endpoint()
    except Exception as error:
        endpoint = None
        error_message = str(error) or (
            "Windows didn't report a current audio output device."
        )
    else:
        error_message = None

    if endpoint is not None and endpoint.name:
        result = {"name": endpoint.name}
    else:
        result = {
            "error": (
                error_message
                or "Windows didn't report a current audio output device."
            )
        }

    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/runtime/instance")
def runtime_instance_route():

    _require_loopback_request()

    response = jsonify(
        {
            "instance": runtime_instance_id,
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _player_detection_response(extra=None, status=200):

    rows = _detected_players()
    body = {
        "players": rows,
        "signature": _players_signature(rows),
        "installed_count": sum(1 for row in rows if row["installed"]),
        **(extra or {}),
    }
    response = jsonify(body)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _require_player_detection_token():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)


@home.post("/players/detect")
def players_detect_route():
    # "wider" is the user's explicit go-ahead to look through this PC's
    # drives (slow), asked for separately from the quick check.

    _require_player_detection_token()

    before = {
        row["id"]
        for row in _detected_players(fresh=True)
        if row["installed"]
    }
    searched = request.form.get("wider") == "1"
    search_found = {}

    if searched:
        try:
            search_found = {
                identifier: str(path)
                for identifier, path in player_detector.search_drives(
                    # Only look for what is still missing.
                    identifiers=[
                        row["id"]
                        for row in _detected_players()
                        if not row["installed"]
                    ]
                ).items()
            }
        except Exception:
            search_found = {}

    rows = _detected_players(fresh=True)
    names = {row["id"]: row["name"] for row in rows}
    newly_found = [
        names[row["id"]]
        for row in rows
        if row["installed"] and row["id"] not in before
    ]

    return _player_detection_response(
        {
            "searched": searched,
            "newly_found": newly_found,
            "search_found": search_found,
        }
    )


@home.post("/players/location")
def players_location_route():

    _require_player_detection_token()

    identifier = request.form.get("player", "")

    try:
        path = player_detector.set_manual_location(
            identifier,
            request.form.get("path", ""),
        )
    except PlayerLocationError as error:
        return _player_detection_response(
            {"ok": False, "message": str(error)},
            status=400,
        )

    return _player_detection_response(
        {"ok": True, "message": f"Found it: {path}"}
    )


@home.post("/players/location/forget")
def players_location_forget_route():

    _require_player_detection_token()

    player_detector.forget_manual_location(request.form.get("player", ""))
    return _player_detection_response({"ok": True})


def _guide_controller(identifier):

    return {
        "mpc-hc": mpc_hc_controller,
        "mpc-be": mpc_be_controller,
        "vlc": vlc_controller,
        "jellyfin": jellyfin_controller,
        "emby": emby_controller,
        "plex": plex_controller,
        "kodi": kodi_controller,
        "mpv": mpv_controller,
        "potplayer": potplayer_controller,
        "stremio": stremio_controller,
        "nuvio": nuvio_controller,
    }.get(identifier)


# The desktop apps of Jellyfin and Emby are detected under their own ids but
# are set up through the server's guide. Without this the green "found on
# this PC" notice and the setup link never appeared for them (test PC,
# 8 October 2026: Emby Theater found, no banner).
_CLIENT_APP_GUIDE_IDS = {
    "jellyfin-media-player": "jellyfin",
    "emby-theater": "emby",
}


def _guided_player_links(rows=None):
    """Installed players that have a setup guide, for links on cards and in
    the wizard."""

    rows = _detected_players() if rows is None else rows
    links = []
    seen = set()

    for row in rows:
        guide_id = _CLIENT_APP_GUIDE_IDS.get(row["id"], row["id"])

        if (
            row["installed"]
            and guide_id in PLAYER_GUIDES
            and guide_id not in seen
        ):
            seen.add(guide_id)
            links.append({"id": guide_id, "name": row["name"]})

    return links


def _new_player_notices():
    """Guided players found on this PC that the person has not been shown the
    guide for yet. An install that predates this notice is not nagged about
    what it already has: the first look records everything present as seen."""

    rows = _detected_players()
    # A player that is too old gets the red "needs updating" notice instead.
    # Telling the person to set up that same old version contradicted it (test
    # PC, 6 October 2026); the "found" notice appears once it is current.
    too_old = {row["id"] for row in rows if row.get("outdated")}
    guided = [
        item
        for item in _guided_player_links(rows)
        if item["id"] not in too_old
    ]
    store = player_detector.store

    try:
        seen = store.seen()
    except Exception:
        return []

    if seen is None:
        try:
            existing_install = bool(setup_profile_manager.completed())
        except Exception:
            existing_install = False

        if existing_install:
            try:
                store.mark_seen([item["id"] for item in guided])
            except Exception:
                pass

            return []

        seen = []

    return [item for item in guided if item["id"] not in seen]


def _guide_field_values(guide, profile, submitted=None):
    """What each of the guide's StreamGaffer settings currently holds, or what
    the person just typed when a save was refused (so nothing typed is lost)."""

    playback = ((profile or {}).get("media") or {}).get("playback") or {}
    providers = list((profile or {}).get("providers") or [])
    provider = PROVIDER_NAMES_FOR_GUIDES.get(guide.identifier)
    values = {}

    for field in guide.fields:
        if field.kind == "secret":
            # Never sent back to the page: only whether one is saved.
            try:
                values[field.name] = secure_settings_store.configured(
                    getattr(SecureSettingsStore, field.secret_name)
                )
            except SecureSettingsError:
                values[field.name] = False
        elif submitted is not None:
            if field.kind in ("number", "text", "choice"):
                values[field.name] = str(submitted.get(field.name, ""))
            else:
                values[field.name] = submitted.get(field.name) == "on"
        elif field.kind in ("number", "text"):
            values[field.name] = playback.get(field.profile_key, "")
        elif field.kind == "choice":
            values[field.name] = playback.get(
                field.profile_key, field.choices[0][0]
            )
        elif field.kind == "monitoring":
            choice = None

            if field.monitoring_of:
                source = next(
                    f for f in guide.fields if f.name == field.monitoring_of
                )
                choice = playback.get(source.profile_key)

            values[field.name] = (
                _guide_provider(guide, field, choice) in providers
            )
        elif field.kind == "copy":
            values[field.name] = None
        else:
            values[field.name] = bool(playback.get(field.profile_key))

    return values


# The player a Stremio setup page watches: the one Stremio opens its films in.
EXTERNAL_PLAYER_PROVIDERS = {
    "mpv": "mpv",
    "mpc-hc": "MPC-HC",
    "mpc-be": "MPC-BE",
    "vlc": "VLC",
}


def _guide_provider(guide, field, choice=None):
    """The Playback monitoring entry a guide's monitoring tick stands for."""

    if field.monitoring_of:
        return EXTERNAL_PLAYER_PROVIDERS.get(choice or "mpv", "mpv")

    return PROVIDER_NAMES_FOR_GUIDES.get(guide.identifier)


def _guide_extras(guide):
    """Values the page supplies for its "copy" boxes."""

    if guide.identifier == "nuvio":
        try:
            readiness = _nuvio_bridge_readiness()
        except Exception:
            return {}

        if readiness.get("manifest_available") and readiness.get("manifest_url"):
            return {"manifest_url": readiness["manifest_url"]}

    return {}


PROVIDER_NAMES_FOR_GUIDES = {
    "mpc-hc": "MPC-HC",
    "mpc-be": "MPC-BE",
    "vlc": "VLC",
    "jellyfin": "Jellyfin",
    "emby": "Emby",
    "plex": "Plex",
    "kodi": "Kodi",
    "mpv": "mpv",
    "potplayer": "PotPlayer",
    "nuvio": "Nuvio",
}


def _guide_secret_saved(guide):
    """Whether the guide's password or key is saved (None if it has none)."""

    for field in guide.fields:
        if field.kind == "secret":
            try:
                return bool(
                    secure_settings_store.configured(
                        getattr(SecureSettingsStore, field.secret_name)
                    )
                )
            except SecureSettingsError:
                return False

    return None


def _guide_checks(guide, profile):
    """The "does it work yet?" list for one guide, for its own page and for
    the wizard's list of players."""

    if guide.identifier == "stremio":
        playback = ((profile or {}).get("media") or {}).get("playback") or {}
        chosen = str(playback.get("stremio_external_player") or "mpv")

        try:
            status = stremio_controller.status()
        except Exception:
            status = {}

        return run_stremio_checks(
            _detected_players(),
            profile,
            status,
            {
                "mpv": mpv_controller,
                "mpc-hc": mpc_hc_controller,
                "mpc-be": mpc_be_controller,
                "vlc": vlc_controller,
            }.get(chosen, mpv_controller),
            association=m3u_default_application(),
        )

    if guide.identifier == "nuvio":
        try:
            status = nuvio_controller.status()
        except Exception:
            status = {}

        try:
            readiness = _nuvio_bridge_readiness(status)
        except Exception:
            readiness = {}

        return run_nuvio_checks(
            _detected_players(), profile, status, readiness
        )

    if guide.kind == "server":
        return run_server_checks(
            guide.identifier,
            profile,
            _guide_controller(guide.identifier),
            key_saved=_guide_secret_saved(guide),
            key_noun=next(
                (f.noun for f in guide.fields if f.kind == "secret"),
                "API key",
            ),
            key_required=not any(
                f.optional for f in guide.fields if f.kind == "secret"
            ),
            shared_server=guide.shared_server,
        )

    return run_player_guide_checks(
        guide.identifier,
        _detected_players(),
        profile,
        _guide_controller(guide.identifier),
        minimum_version=guide.minimum_version,
        association=m3u_default_application(),
        password_saved=(
            _vlc_setting_status()["configured"]
            if guide.identifier == "vlc"
            else None
        ),
    )


def _render_player_guide(
    guide,
    form_error=None,
    submitted=None,
    saved=False,
    restart_needed=False,
    wizard=False,
):

    try:
        profile = setup_profile_manager.snapshot()
    except SetupProfileError:
        profile = None

    try:
        player_detector.store.mark_seen([guide.identifier])
    except Exception:
        pass

    checks = _guide_checks(guide, profile)
    guide_row = next(
        (row for row in _detected_players() if row["id"] == guide.identifier),
        {},
    )

    try:
        ticked_steps = player_detector.store.ticks(guide.identifier)
    except Exception:
        ticked_steps = []

    response = make_response(
        render_template(
            "player_guide.html",
            guide=guide,
            version_problem=(
                guide_row.get("problem") if guide_row.get("outdated") else None
            ),
            checks=checks,
            ticked_now=restart_needed or request.args.get("ticked") == "1",
            saved=saved,
            wizard=wizard,
            found_note=guide.kind == "player",
            found_here=bool(guide_row.get("installed")),
            extras=_guide_extras(guide),
            form_error=form_error,
            field_values=_guide_field_values(guide, profile, submitted),
            advanced_open=any(
                (
                    _guide_field_values(guide, profile, submitted).get(field.name)
                    != field.choices[0][0]
                    if field.kind == "choice"
                    else _guide_field_values(guide, profile, submitted).get(field.name)
                )
                for field in guide.fields
                if field.advanced
            ),
            ticked_steps=(
                submitted.getlist("ticks")
                if submitted is not None
                else ticked_steps
            ),
            runtime_instance=runtime_instance_id,
            settings_management_token=settings_management_token,
        )
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _wizard_player_rows(profile):
    """The players (and servers already given an address) the wizard offers
    to set up, each with whether its checks are all clear, and the guides for
    servers not yet set up."""

    rows = []
    shown = set()

    def row_for(guide, name):
        checks = _guide_checks(guide, profile)
        todo = [check["label"] for check in checks if check["state"] == "todo"]
        return {
            "id": guide.identifier,
            "name": name,
            "ready": not todo,
            "todo": todo,
        }

    for item in _guided_player_links():
        guide = guide_for(item["id"])

        if guide is not None:
            rows.append(row_for(guide, item["name"]))
            shown.add(guide.identifier)

    playback = ((profile or {}).get("media") or {}).get("playback") or {}

    for guide in PLAYER_GUIDES.values():
        if (
            guide.kind == "server"
            and str(playback.get(f"{guide.identifier}_host") or "").strip()
        ):
            rows.append(row_for(guide, guide.name))
            shown.add(guide.identifier)

    others = [
        {"id": guide.identifier, "name": guide.name}
        for guide in PLAYER_GUIDES.values()
        if guide.kind == "server" and guide.identifier not in shown
    ]

    return rows, others


@home.get("/first-run/players")
def first_run_players_route():
    # The last step of the wizard: after the basics are saved, walk through
    # each player StreamGaffer found, one guide page at a time. It comes after
    # the save on purpose: a guide page saves into the same profile, and the
    # wizard's own form would overwrite it if the two overlapped.

    try:
        profile = setup_profile_manager.snapshot()
    except SetupProfileError:
        profile = None

    rows, others = _wizard_player_rows(profile)
    response = make_response(
        render_template(
            "first_run_players.html",
            rows=rows,
            others=others,
            settings_management_token=settings_management_token,
        )
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/players/<player_id>/guide")
def player_guide_route(player_id):

    guide = guide_for(player_id)

    if guide is None:
        abort(404)

    return _render_player_guide(
        guide,
        saved=request.args.get("saved") == "1",
        restart_needed=request.args.get("restart") == "1",
        wizard=request.args.get("wizard") == "1",
    )


@home.get("/players/<player_id>/guide/save")
def player_guide_save_page_route(player_id):
    # A refused save is shown at the save address; reloading that page asks
    # the browser for it again with a GET, so send it back to the guide.

    guide = guide_for(player_id)

    if guide is None:
        abort(404)

    return redirect(
        url_for("home.player_guide_route", player_id=guide.identifier)
    )


@home.post("/players/<player_id>/guide/save")
def player_guide_save_route(player_id):
    # One save for everything on the guide page: StreamGaffer's own settings
    # for the player (the same saved profile Setup writes) and which of the
    # player-side steps the person has ticked off. "restart" answers with
    # JSON so the page can restart StreamGaffer itself afterwards.

    guide = guide_for(player_id)

    if guide is None:
        abort(404)

    _require_player_detection_token()

    action = request.form.get("action", "save")
    wants_json = action == "restart"
    wizard = request.form.get("wizard") == "1"

    def refused(message):

        if wants_json:
            return jsonify({"ok": False, "error": message}), 400

        return _render_player_guide(
            guide,
            form_error=message,
            submitted=request.form,
            wizard=wizard,
        ), 400

    try:
        current = setup_profile_manager.snapshot()
    except SetupProfileError:
        abort(409)

    before = _guide_field_values(guide, current)
    playback = current["media"]["playback"]
    providers = list(current.get("providers", []))
    provider = PROVIDER_NAMES_FOR_GUIDES.get(guide.identifier)

    new_secrets = []

    for field in guide.fields:
        if field.kind in ("number", "text"):
            typed = str(request.form.get(field.name, "")).strip()

            if not typed and not field.optional:
                return refused(f"Fill in: {field.label}.")

            playback[field.profile_key] = typed
        elif field.kind == "choice":
            chosen = request.form.get(field.name, "")

            if chosen not in {value for value, _label in field.choices}:
                return refused(f"Choose one of the options for: {field.label}.")

            playback[field.profile_key] = chosen
        elif field.kind == "secret":
            typed = request.form.get(field.name, "")

            if typed:
                # Checked now, before anything is saved, so a mistyped key
                # does not leave the other settings half-saved.
                try:
                    SecureSettingsStore.validate(
                        getattr(SecureSettingsStore, field.secret_name),
                        typed,
                    )
                except SecureSettingsError as error:
                    return refused(str(error))

                new_secrets.append((field, typed))
        elif field.kind == "monitoring":
            # "Tick it for me" is part of this same form (action "tick"), so
            # what was typed is saved with it instead of being thrown away.
            wanted = request.form.get(field.name) == "on" or action == "tick"
            target = provider

            if field.monitoring_of:
                source = next(
                    f for f in guide.fields if f.name == field.monitoring_of
                )
                target = _guide_provider(
                    guide, field, playback.get(source.profile_key)
                )

            if wanted and target not in providers:
                providers.append(target)
            elif not wanted and target in providers:
                providers.remove(target)
        elif field.kind == "copy":
            continue
        else:
            playback[field.profile_key] = request.form.get(field.name) == "on"

    current["providers"] = [
        name
        for name in SetupProfileManager.SUPPORTED_PROVIDERS
        if name in providers
    ]

    try:
        setup_profile_manager.save(
            current,
            mark_complete=setup_profile_manager.completed(),
        )
        service_status.reload()

        # Passwords go to the encrypted store only after the rest saved, and
        # are never written to the profile.
        for field, typed in new_secrets:
            secure_settings_store.set(
                getattr(SecureSettingsStore, field.secret_name), typed
            )
    except (SetupProfileError, OnboardingError, SecureSettingsError) as error:
        return refused(str(error))

    valid_steps = {step.key for step in guide.in_player}

    try:
        player_detector.store.set_ticks(
            guide.identifier,
            [
                key
                for key in request.form.getlist("ticks")
                if key in valid_steps
            ],
        )
    except Exception:
        pass

    after = _guide_field_values(guide, setup_profile_manager.snapshot())
    restart_needed = before != after

    if wants_json:
        return jsonify({"ok": True, "restart_needed": restart_needed})

    if action == "wizard":
        return redirect(url_for("home.first_run_players_route"))

    args = {"player_id": guide.identifier, "saved": "1"}

    if action == "tick":
        # The page then shows its own "Restart StreamGaffer now" notice.
        args["ticked"] = "1"

    if wizard:
        args["wizard"] = "1"
    elif restart_needed and action != "tick":
        args["restart"] = "1"

    return redirect(
        url_for("home.player_guide_route", **args)
        + ("#checks" if action in ("check", "tick") else "")
    )

@home.post("/players/<player_id>/guide/monitoring")
def player_guide_monitoring_route(player_id):
    # The one fix the guide offers: tick the player under Playback
    # monitoring. It only takes effect once StreamGaffer restarts, which the
    # page then offers.

    guide = guide_for(player_id)

    if guide is None:
        abort(404)

    _require_player_detection_token()

    try:
        current = setup_profile_manager.snapshot()
    except SetupProfileError:
        abort(409)

    if guide.identifier == "stremio":
        # Stremio is watched through the player it opens its films in.
        provider = EXTERNAL_PLAYER_PROVIDERS.get(
            current["media"]["playback"].get("stremio_external_player")
            or "mpv",
            "mpv",
        )
    else:
        provider = PROVIDER_NAMES_FOR_GUIDES[guide.identifier]

    providers = list(current.get("providers", []))

    if provider not in providers:
        providers.append(provider)
        current["providers"] = [
            name
            for name in SetupProfileManager.SUPPORTED_PROVIDERS
            if name in providers
        ]

        try:
            setup_profile_manager.save(
                current,
                mark_complete=setup_profile_manager.completed(),
            )
            service_status.reload()
        except SetupProfileError:
            abort(409)

    wizard_args = {"wizard": "1"} if request.form.get("wizard") == "1" else {}

    return redirect(
        url_for(
            "home.player_guide_route",
            player_id=guide.identifier,
            ticked="1",
            **wizard_args,
        )
        + "#checks"
    )


@home.post("/players/<player_id>/guide/dismiss")
def player_guide_dismiss_route(player_id):

    if guide_for(player_id) is None:
        abort(404)

    _require_player_detection_token()

    try:
        player_detector.store.mark_seen([player_id])
    except Exception:
        pass

    return jsonify({"ok": True})


@home.post("/setup/restart")
def setup_restart_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    keep_window_through_restart()
    spawn_restart_helper()
    schedule_runtime_stop()

    return jsonify(
        {
            "status": "restarting",
            "previous_instance": runtime_instance_id,
            "message": (
                "StreamGaffer is restarting. This window will reload "
                "automatically when it is ready, which can take up to "
                "fifteen seconds."
            ),
        }
    )


@home.post("/setup/television/pair")
def television_pair_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        if television_manager.pairing_requires_code():
            name, _mac = television_manager.start_pairing()
            status = "pairing_code"
            message = (
                "Watch the television screen for a 6-digit code, then "
                "enter it below to finish pairing "
                f"{name or 'the television'}."
            )
        else:
            television_manager.pair()
            status = "updated"
            adapter = television_manager.configured()
            adapter_name = (
                adapter.adapter_name if adapter is not None else "television"
            )
            message = (
                f"The {adapter_name} television approved StreamGaffer's "
                "read-only monitor. StreamGaffer cannot change its power, "
                "input or picture settings."
            )
    except (TelevisionPairingError, SecureSettingsError) as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.setup_route",
            setup_status=status,
            setup_message=message,
        )
    )


@home.post("/setup/television/pair/code")
def television_pair_code_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        television_manager.finish_pairing(
            request.form.get("code", "")
        )
        status = "updated"
        message = (
            "The Android TV approved StreamGaffer's read-only monitor. "
            "StreamGaffer cannot change its power, input or picture "
            "settings."
        )
    except (TelevisionPairingError, SecureSettingsError) as error:
        television_manager.cancel_pairing()
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.setup_route",
            setup_status=status,
            setup_message=message,
        )
    )


@home.get("/pair")
def television_pair_link_route():

    if television_manager.verify_access_token(request.args.get("token", "")):
        return render_template(
            "tv_pair.html",
            state="entry",
            tv_name=television_manager.pairing_tv_name(),
            token=request.args.get("token", ""),
            expires_in=television_manager.access_token_seconds_remaining(),
        )

    return render_template("tv_pair.html", state="expired")


@home.post("/pair/code")
def television_pair_link_code_route():

    token = request.form.get("token", "")

    if not television_manager.verify_access_token(token):
        return render_template("tv_pair.html", state="expired")

    tv_name = television_manager.pairing_tv_name()

    try:
        television_manager.finish_pairing(
            request.form.get("code", "")
        )

        # This page's own secret is a short-lived, single-purpose TV
        # pairing token - it must never also hand over the mobile app's
        # own bearer token, a separate and longer-lived credential, to
        # whoever happens to hold the /pair link (flagged in a security
        # review; see docs/mobile-tls.md).
        return render_template(
            "tv_pair.html",
            state="success",
            tv_name=tv_name,
        )
    except (TelevisionPairingError, SecureSettingsError) as error:
        television_manager.cancel_pairing()
        return render_template(
            "tv_pair.html",
            state="rejected",
            tv_name=tv_name,
            error_message=str(error),
        )


@home.post("/setup/receiver/share/import")
def receiver_share_import_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        setup_profile_manager.apply_receiver_share_snippet(
            request.form.get("snippet", "")
        )
        service_status.reload()
        status = "shared"
        message = (
            "The shared receiver settings were applied."
        )
    except SetupProfileError as error:
        status = "share_failed"
        message = str(error)

    return redirect(
        url_for(
            "home.setup_route",
            setup_status=status,
            setup_message=message,
        )
    )


@home.post("/setup/player/share/import")
def player_share_import_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        setup_profile_manager.apply_player_share_snippet(
            request.form.get("snippet", "")
        )
        service_status.reload()
        status = "shared"
        message = (
            "The shared player settings were applied."
        )
    except SetupProfileError as error:
        status = "share_failed"
        message = str(error)

    return redirect(
        url_for(
            "home.setup_route",
            setup_status=status,
            setup_message=message,
        )
    )


@home.post("/settings/profile/export")
def profile_export_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    try:
        text = setup_profile_manager.export_text()
    except SetupProfileError as error:
        return redirect(
            url_for(
                "home.settings_route",
                settings_status="failed",
                settings_message=str(error),
            )
        )

    response = Response(
        text,
        mimetype="application/json",
    )
    response.headers["Content-Disposition"] = (
        "attachment; filename=orion-profile.json"
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"

    return response


@home.post("/settings/profile/import")
def profile_import_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    upload = request.files.get("profile")

    try:
        if upload is None or not upload.filename:
            raise SetupProfileError(
                "Choose a StreamGaffer profile JSON file."
            )

        content = upload.stream.read(
            setup_profile_manager.MAX_IMPORT_BYTES + 1
        )
        setup_profile_manager.import_bytes(content)
        service_status.reload()
        status = "updated"
        message = (
            "The StreamGaffer profile was imported. Restart StreamGaffer "
            "before the next playback session."
        )
    except SetupProfileError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.post("/settings/tmdb")
def tmdb_settings_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    action = request.form.get("action", "save")

    try:
        if action == "remove":
            removed = secure_settings_store.delete(
                SecureSettingsStore.TMDB_API_KEY
            )
            status = "updated"
            message = (
                "The TMDb API key was removed."
                if removed
                else "No TMDb API key was stored."
            )
        elif action == "save":
            secure_settings_store.set(
                SecureSettingsStore.TMDB_API_KEY,
                request.form.get("api_key", ""),
            )
            status = "updated"
            message = (
                "The TMDb API key was encrypted and saved "
                "for this Windows account."
            )
        else:
            abort(400)
    except SecureSettingsError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.post("/settings/jellyfin")
def jellyfin_settings_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    action = request.form.get("action", "save")

    try:
        if action == "remove":
            removed = secure_settings_store.delete(
                SecureSettingsStore.JELLYFIN_API_KEY
            )
            status = "updated"
            message = (
                "The Jellyfin API key was removed."
                if removed
                else "No Jellyfin API key was stored."
            )
        elif action == "save":
            secure_settings_store.set(
                SecureSettingsStore.JELLYFIN_API_KEY,
                request.form.get("api_key", ""),
            )
            status = "updated"
            message = (
                "The Jellyfin API key was encrypted and saved "
                "for this Windows account."
            )
        else:
            abort(400)
    except SecureSettingsError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.post("/settings/emby")
def emby_settings_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    action = request.form.get("action", "save")

    try:
        if action == "remove":
            removed = secure_settings_store.delete(
                SecureSettingsStore.EMBY_API_KEY
            )
            status = "updated"
            message = (
                "The Emby API key was removed."
                if removed
                else "No Emby API key was stored."
            )
        elif action == "save":
            secure_settings_store.set(
                SecureSettingsStore.EMBY_API_KEY,
                request.form.get("api_key", ""),
            )
            status = "updated"
            message = (
                "The Emby API key was encrypted and saved "
                "for this Windows account."
            )
        else:
            abort(400)
    except SecureSettingsError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.post("/settings/plex")
def plex_settings_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    action = request.form.get("action", "save")

    try:
        if action == "remove":
            removed = secure_settings_store.delete(
                SecureSettingsStore.PLEX_TOKEN
            )
            status = "updated"
            message = (
                "The Plex token was removed."
                if removed
                else "No Plex token was stored."
            )
        elif action == "save":
            secure_settings_store.set(
                SecureSettingsStore.PLEX_TOKEN,
                request.form.get("api_key", ""),
            )
            status = "updated"
            message = (
                "The Plex token was encrypted and saved "
                "for this Windows account."
            )
        else:
            abort(400)
    except SecureSettingsError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.post("/settings/kodi")
def kodi_settings_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    action = request.form.get("action", "save")

    try:
        if action == "remove":
            removed = secure_settings_store.delete(
                SecureSettingsStore.KODI_PASSWORD
            )
            status = "updated"
            message = (
                "The Kodi password was removed."
                if removed
                else "No Kodi password was stored."
            )
        elif action == "save":
            secure_settings_store.set(
                SecureSettingsStore.KODI_PASSWORD,
                request.form.get("api_key", ""),
            )
            status = "updated"
            message = (
                "The Kodi password was encrypted and saved "
                "for this Windows account."
            )
        else:
            abort(400)
    except SecureSettingsError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.post("/settings/vlc")
def vlc_settings_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    action = request.form.get("action", "save")

    try:
        if action == "remove":
            removed = secure_settings_store.delete(
                SecureSettingsStore.VLC_PASSWORD
            )
            status = "updated"
            message = (
                "The VLC password was removed."
                if removed
                else "No VLC password was stored."
            )
        elif action == "save":
            secure_settings_store.set(
                SecureSettingsStore.VLC_PASSWORD,
                request.form.get("api_key", ""),
            )
            status = "updated"
            message = (
                "The VLC password was encrypted and saved "
                "for this Windows account."
            )
        else:
            abort(400)
    except SecureSettingsError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.settings_route",
            settings_status=status,
            settings_message=message,
        )
    )


@home.get("/diagnostics")
def diagnostics_route():

    services = service_status.get_all()

    snapshot = system_diagnostics.run(
        services=services,
        force=(
            request.args.get("refresh") == "1"
        ),
    )

    fix_status = request.args.get("fix_status")

    return render_template(
        "diagnostics.html",
        diagnostics=snapshot,
        cinema_state=cinema_state_monitor.get(),
        safe_report=system_diagnostics.report(
            snapshot
        ),
        service_control_token=service_control_token,
        fix_result=(
            {
                "ok": fix_status == "fixed",
                "message": request.args.get("fix_message", ""),
            }
            if fix_status in ("fixed", "failed")
            else None
        ),
    )


@home.post("/diagnostics/protect-connections")
def diagnostics_protect_connections_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):
        abort(403)

    result = system_diagnostics.protect_connections()

    return redirect(
        url_for(
            "home.diagnostics_route",
            fix_status=(
                "fixed"
                if result["ok"]
                else "failed"
            ),
            fix_message=result["message"],
        )
    )


@home.post("/diagnostics/restart")
def diagnostics_restart_route():

    # Same mechanism as Setup's own restart (/setup/restart), offered
    # here so finishing connection protection never means leaving the
    # page to find the tray icon.
    if not tokens_match(
        request.form.get("token", ""),
        service_control_token,
    ):
        abort(403)

    keep_window_through_restart()
    spawn_restart_helper()
    schedule_runtime_stop()

    return jsonify(
        {
            "status": "restarting",
            "previous_instance": runtime_instance_id,
        }
    )


@home.post("/diagnostics/fix-player-connection")
def diagnostics_fix_player_connection_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):
        abort(403)

    result = system_diagnostics.fix_player_connection(
        request.form.get("player_id", "")
    )

    return redirect(
        url_for(
            "home.diagnostics_route",
            fix_status=(
                "fixed"
                if result["ok"]
                else "failed"
            ),
            fix_message=result["message"],
        )
    )


def _combined_diagnostics_report_text():

    snapshot = system_diagnostics.run(
        services=service_status.get_all()
    )

    report_text = system_diagnostics.report(snapshot)
    live_state = cinema_state_monitor.get()
    if (
        live_state.get("active")
        and live_state.get("components", {}).get("display", {}).get("status")
        == "warning"
    ):
        report_text += (
            "\nACTIVE EMBY DISPLAY CHECK\n"
            + live_state["components"]["display"]["message"]
            + "\n"
        )
    checkup_snapshot = cinema_checkup.latest()

    if checkup_snapshot is None:
        report_text += (
            "\nCINEMA CHECKUP\n"
            "Cinema Checkup has not been run yet - run it from the "
            "Cinema Checkup page to include its results here.\n"
        )
    else:
        report_text += (
            "\nLAST SAVED CINEMA CHECKUP "
            f"(generated {checkup_snapshot.get('generated_at') or 'unknown'})\n"
            "This is the saved result from the last time Cinema Checkup was "
            "run. It can differ from the live checks above.\n"
        )
        report_text += cinema_checkup.report(checkup_snapshot)

    return report_text


@home.get("/diagnostics/report")
def diagnostics_report_route():

    report_text = _combined_diagnostics_report_text()

    response = Response(
        report_text,
        mimetype="text/plain",
    )

    response.headers["Content-Disposition"] = (
        "attachment; filename=streamgaffer-diagnostics.txt"
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"

    return response


@home.get("/checkup")
def cinema_checkup_route():

    result = None
    result_status = request.args.get(
        "checkup_status"
    )
    result_message = request.args.get(
        "checkup_message"
    )

    if result_status and result_message:
        result = {
            "status": result_status,
            "message": result_message,
        }

    response = make_response(
        render_template(
            "cinema_checkup.html",
            checkup=cinema_checkup.latest(),
            cinema_checkup_token=(
                cinema_checkup_token
            ),
            result=result,
            playback_active=bool(
                audio_guidance_status.get().get("active")
            ),
        )
    )
    response.headers["Cache-Control"] = (
        "no-store, max-age=0"
    )

    return response


@home.post("/checkup/run")
def cinema_checkup_run_route():

    if not tokens_match(
        request.form.get("token", ""),
        cinema_checkup_token,
    ):
        abort(403)

    try:
        snapshot = cinema_checkup.run(
            services=service_status.get_all(),
            playback_active=bool(
                audio_guidance_status.get().get("active")
            ),
        )
        status = (
            "updated"
            if snapshot["status"] == "healthy"
            else "current"
        )
        message = (
            "Cinema Checkup completed: "
            + snapshot["label"]
            + "."
        )
    except CinemaCheckupError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.cinema_checkup_route",
            checkup_status=status,
            checkup_message=message,
        )
    )


@home.post("/checkup/acknowledge-notes")
def cinema_checkup_acknowledge_route():

    if not tokens_match(
        request.form.get("token", ""),
        cinema_checkup_token,
    ):
        abort(403)

    try:
        acknowledged = cinema_checkup.acknowledge_notes()
        status = "updated" if acknowledged else "current"
        message = (
            "Cinema Checkup notes marked as read."
            if acknowledged
            else "Cinema Checkup has no unread notes."
        )
    except CinemaCheckupError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.cinema_checkup_route",
            checkup_status=status,
            checkup_message=message,
        )
    )


@home.post("/containers/<container_slug>/update")
def container_update_route(container_slug):

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        container_update_token,
    ):

        abort(403)

    if (
        container_slug
        not in container_updater.containers
    ):

        abort(404)

    update_information = next(
        (
            container
            for container
            in container_update_status.get_all()
            if (
                container["slug"]
                == container_slug
            )
        ),
        None,
    )

    if (
        update_information is None
        or (
            update_information[
                "update_available"
            ]
            is not True
        )
    ):

        return redirect(
            url_for(
                "home.operations_route",
                update_status="current",
                update_message=(
                    "No update is currently "
                    "available for that container."
                ),
            )
        )

    result = container_updater.update(
        container_slug
    )

    return redirect(
        url_for(
            "home.operations_route",
            update_status=result["status"],
            update_message=result["message"],
        )
    )


@home.post("/services/<service_slug>/remove")
def optional_service_remove_route(service_slug):

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        optional_service_token,
    ):

        abort(403)

    definition = (
        optional_service_manager
        .optional_services
        .get(service_slug)
    )

    if definition is None:

        abort(404)

    configured = any(
        getattr(
            service,
            "container",
            None,
        )
        == definition["container"]
        for service in service_status.services
    )

    if not configured:

        return redirect(
            url_for(
                "home.operations_route",
                update_status="current",
                update_message=(
                    f"{definition['name']} "
                    "has already been removed."
                ),
            )
        )

    result = (
        optional_service_manager.remove(
            service_slug
        )
    )

    if result["ok"]:

        service_status.reload()

    result_status = result["status"]

    if result["ok"]:

        result_status = "updated"

    return redirect(
        url_for(
            "home.operations_route",
            update_status=result_status,
            update_message=result["message"],
        )
    )


def _monitored_service_redirect(result):

    status = result["status"]

    if status == "removed":
        page_status = "updated"
    elif status == "missing":
        page_status = "current"
    else:
        page_status = "failed"

    destination = request.form.get(
        "return_to",
        "operations",
    )
    message = result["message"]

    # Setup and Settings only style "updated" as success. Forgetting
    # something that is already gone is still a successful no-op.
    if destination in {"setup", "settings"} and page_status == "current":
        page_status = "updated"

    if destination == "setup":
        return redirect(
            url_for(
                "home.setup_route",
                setup_status=page_status,
                setup_message=message,
            )
        )

    if destination == "settings":
        return redirect(
            url_for(
                "home.settings_route",
                settings_status=page_status,
                settings_message=message,
            )
        )

    return redirect(
        url_for(
            "home.operations_route",
            update_status=page_status,
            update_message=message,
        )
    )


@home.post("/services/<service_slug>/forget")
def monitored_service_remove_route(service_slug):

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        monitored_service_token,
    ):
        abort(403)

    result = monitored_service_removal.forget_service(
        service_slug
    )

    if result["status"] == "removed":
        service_status.reload()

    return _monitored_service_redirect(result)


@home.post("/connections/<connection_id>/forget")
def playback_connection_remove_route(connection_id):

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        monitored_service_token,
    ):
        abort(403)

    result = monitored_service_removal.forget_connection(
        connection_id
    )

    if result["status"] == "removed":
        service_status.reload()

    return _monitored_service_redirect(result)


@home.get("/services/<service_slug>")
def service_view_route(service_slug):

    service = service_status.get(
        service_slug
    )

    if service is None:

        abort(404)

    service_result = None

    result_status = request.args.get(
        "service_status"
    )

    result_message = request.args.get(
        "service_message"
    )

    if result_status and result_message:

        service_result = {
            "status": result_status,
            "message": result_message,
        }

    stremio_status = None
    template_status = None
    nuvio_bridge_status = None

    if service["slug"] == "aiostreams":

        stremio_status = (
            stremio_controller.status()
        )

        template_status = (
            aiostreams_template_updates.status(
                service["url"],
                force=(
                    request.args.get(
                        "template_refresh"
                    )
                    == "1"
                ),
            )
        )
        nuvio_bridge_status = (
            _nuvio_bridge_readiness()
        )

    return render_template(
        "service.html",
        service=service,
        service_control_token=service_control_token,
        service_result=service_result,
        stremio_status=stremio_status,
        template_status=template_status,
        template_update_token=(
            template_update_token
        ),
        nuvio_bridge_status=nuvio_bridge_status,
        monitored_service_token=monitored_service_token,
    )


def _valid_template_token():

    return tokens_match(
        request.form.get("token", ""),
        template_update_token,
    )


def _aiostreams_service():

    service = service_status.get(
        "aiostreams"
    )

    if service is None:
        abort(404)

    return service


@home.post("/services/aiostreams/template/link")
def aiostreams_template_link_route():

    if not _valid_template_token():
        abort(403)

    service = _aiostreams_service()

    try:
        state = aiostreams_template_updates.link(
            service["url"],
            request.form.get("uuid", ""),
            request.form.get("password", ""),
        )

        installed = state.get(
            "applied_version"
        )

        message = (
            "AIOStreams linked securely. "
            + (
                f"Tamtaro {installed} is installed."
                if installed
                else (
                    "No applied Tamtaro Complete version "
                    "was recorded."
                )
            )
        )
        status = "updated"
    except TemplateUpdateError as error:
        status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.service_view_route",
            service_slug="aiostreams",
            service_status=status,
            service_message=message,
            template_refresh="1",
        )
    )


@home.post("/services/aiostreams/template/unlink")
def aiostreams_template_unlink_route():

    if not _valid_template_token():
        abort(403)

    service = _aiostreams_service()
    aiostreams_template_updates.unlink(
        service["url"]
    )

    return redirect(
        url_for(
            "home.service_view_route",
            service_slug="aiostreams",
            service_status="updated",
            service_message=(
                "The saved AIOStreams link was removed."
            ),
        )
    )


@home.post("/services/aiostreams/template/update")
def aiostreams_template_update_route():

    if not _valid_template_token():
        abort(403)

    service = _aiostreams_service()

    try:
        launch = (
            aiostreams_template_updates
            .update_launch(
                service["url"],
                urlsplit(
                    request.host_url
                ).hostname,
            )
        )
    except TemplateUpdateError as error:
        return redirect(
            url_for(
                "home.service_view_route",
                service_slug="aiostreams",
                service_status="failed",
                service_message=str(error),
                template_refresh="1",
            )
        )

    # A page that opens AIOStreams in a new window, not a redirect and
    # not a form posted to a new window. Found live 2026-10-05: inside
    # StreamGaffer's own window a new-window form post is handed to
    # the default browser as a plain address, which arrived here as a
    # GET and showed "Method Not Allowed". A new-window *link* is
    # handed over correctly.
    response = make_response(
        render_template(
            "aiostreams_update_open.html",
            target=launch["target"],
            requires_browser_unlock=(
                launch["auth_mode"] != "session"
            ),
            back_url=url_for(
                "home.service_view_route",
                service_slug="aiostreams",
                template_refresh="1",
            ),
        )
    )
    response.headers["Cache-Control"] = "no-store"

    if launch["auth_mode"] != "session":
        return response

    max_age = max(
        int(
            launch["expires_at"] / 1000
            - time.time()
        ),
        0,
    )

    response.set_cookie(
        "aiostreams.config-session",
        launch["session_token"],
        max_age=max_age,
        httponly=True,
        samesite="Strict",
        path="/api",
    )
    response.set_cookie(
        "aiostreams.has-config-session",
        "1",
        max_age=max_age,
        httponly=False,
        samesite="Strict",
        path="/",
    )

    return response


@home.post("/services/aiostreams/stremio/launch")
def stremio_launch_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):

        abort(403)

    if service_status.get("aiostreams") is None:

        abort(404)

    result = _launch_stremio()

    if request.form.get("return_to") == "home":

        return redirect(
            url_for(
                "home.home_route",
                update_status=(
                    "updated"
                    if result["ok"]
                    else "failed"
                ),
                update_message=result["message"],
                update_player_id="stremio",
            )
        )

    return redirect(
        url_for(
            "home.service_view_route",
            service_slug="aiostreams",
            service_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            service_message=result["message"],
        )
    )


@home.post("/players/nuvio/launch")
def nuvio_launch_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):

        abort(403)

    result = _launch_nuvio()

    return redirect(
        url_for(
            "home.home_route",
            update_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            update_message=result["message"],
            update_player_id="nuvio",
        )
    )


@home.post("/players/mpc-hc/launch")
def mpc_hc_launch_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):
        abort(403)

    result = mpc_hc_controller.launch()

    return redirect(
        url_for(
            "home.home_route",
            update_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            update_message=result["message"],
            update_player_id="mpc-hc",
        )
    )


@home.post("/players/mpc-be/launch")
def mpc_be_launch_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):
        abort(403)

    result = mpc_be_controller.launch()

    return redirect(
        url_for(
            "home.home_route",
            update_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            update_message=result["message"],
            update_player_id="mpc-be",
        )
    )


@home.post("/players/jellyfin-media-player/launch")
def jellyfin_media_player_launch_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):
        abort(403)

    result = _launch_jellyfin_media_player()

    return redirect(
        url_for(
            "home.home_route",
            update_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            update_message=result["message"],
            update_player_id="jellyfin-media-player",
        )
    )


@home.post("/players/emby-theater/launch")
def emby_theater_launch_route():

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):
        abort(403)

    result = _launch_emby_theater()

    return redirect(
        url_for(
            "home.home_route",
            update_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            update_message=result["message"],
            update_player_id="emby-theater",
        )
    )


@home.post("/players/plex/launch")
def plex_launch_route():

    if not tokens_match(
        request.form.get("token", ""),
        service_control_token,
    ):
        abort(403)

    result = _launch_plex()

    return redirect(
        url_for(
            "home.home_route",
            update_status="updated" if result["ok"] else "failed",
            update_message=result["message"],
            update_player_id="plex",
        )
    )


@home.post("/players/vlc/launch")
def vlc_launch_route():

    if not tokens_match(
        request.form.get("token", ""),
        service_control_token,
    ):
        abort(403)

    result = _launch_vlc()

    return redirect(
        url_for(
            "home.home_route",
            update_status="updated" if result["ok"] else "failed",
            update_message=result["message"],
            update_player_id="vlc",
        )
    )


@home.get("/tray/players")
def tray_players_route():

    _require_loopback_request()
    response = jsonify(
        {
            "token": service_control_token,
            # Only players that are installed on this PC. A player that
            # is not here has no business in the tray menu, even greyed
            # out (Richard, 5 October 2026).
            "players": [
                player
                for player in player_capability_registry.public_catalog()
                if player.get("available")
            ],
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/tray/players/<player_id>/launch")
def tray_player_launch_route(player_id):

    _require_loopback_request()

    if not tokens_match(
        request.form.get("token", ""),
        service_control_token,
    ):
        abort(403)

    try:
        result = player_capability_registry.launch(player_id)
    except KeyError:
        abort(404)

    response = jsonify(result)
    response.status_code = 200 if result.get("ok") else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/players/nuvio/bridge/enable")
def nuvio_bridge_enable_route():

    if not tokens_match(
        request.form.get("token", ""),
        service_control_token,
    ):
        abort(403)

    try:
        readiness = _nuvio_bridge_readiness()

        if not all(
            (
                readiness["service_configured"],
                readiness["linked"],
                readiness["nuvio_installed"],
                readiness["nuvio_supported"],
            )
        ):
            raise SetupProfileError(
                readiness["message"]
            )

        profile = setup_profile_manager.snapshot()

        if "Nuvio" not in profile["providers"]:
            profile["providers"].append("Nuvio")
            setup_profile_manager.save(
                profile,
                mark_complete=(
                    setup_profile_manager.completed()
                ),
            )
            message = (
                "Nuvio playback monitoring was enabled. "
                "Restart StreamGaffer before launching Nuvio."
            )
        else:
            message = "Nuvio playback monitoring is already enabled."

        result_status = "updated"
    except SetupProfileError as error:
        result_status = "failed"
        message = str(error)

    return redirect(
        url_for(
            "home.operations_route",
            update_status=result_status,
            update_message=message,
        )
    )


@home.post("/operations/mobile-api/generate-token")
def mobile_api_token_generate_route():

    if not tokens_match(
        request.form.get("token", ""),
        settings_management_token,
    ):
        abort(403)

    new_token = _generate_mobile_api_token()
    secure_settings_store.set(
        SecureSettingsStore.MOBILE_API_TOKEN,
        new_token,
    )
    # A fresh token has never been used yet - show the QR/token again
    # rather than leaving the panel looking like a still-connected old
    # token was silently kept.
    secure_settings_store.delete(
        SecureSettingsStore.MOBILE_API_CONNECTED
    )

    return redirect(
        url_for(
            "home.operations_route",
            update_status="updated",
            update_message=(
                "A new mobile app token was generated. Any "
                "previously paired app must be given the new one."
            ),
        )
    )


def _require_mobile_api_token():

    try:
        profile = setup_profile_manager.snapshot()
        playback = profile["media"]["playback"]
        enabled = bool(
            playback.get("mobile_api_enabled", False)
        ) and bool(
            playback.get("network_access_enabled", False)
        )
    except Exception:
        enabled = False

    stored_token = secure_settings_store.get(
        SecureSettingsStore.MOBILE_API_TOKEN
    )

    if not enabled or not stored_token:
        abort(403)

    # The mobile API is only ever answered over the encrypted port. The
    # bearer token must not be usable in the clear just because a
    # client (an old app build, a manually-typed address, anyone on the
    # LAN with the token) chose the plain door - and, since 2026-10-05,
    # not because the encrypted listener failed to start either. That
    # used to fail open so the phone kept working; it now fails closed,
    # and Diagnostics says why the phone cannot connect. See
    # app/mobile_tls.py for the one exception, which only automated
    # tests can switch on.
    if not request.is_secure and not plain_mobile_allowed_for_tests():
        abort(403)

    authorization = request.headers.get("Authorization", "")
    prefix = "Bearer "
    presented = (
        authorization[len(prefix):]
        if authorization.startswith(prefix)
        else ""
    )

    if not tokens_match(presented, stored_token):
        abort(403)

    # First real, authenticated call from an app using this token -
    # written once, not on every call, since a DPAPI re-encrypt on
    # every status poll would be wasteful for a marker that never
    # changes again until the token itself is regenerated.
    if not secure_settings_store.get(
        SecureSettingsStore.MOBILE_API_CONNECTED
    ):
        secure_settings_store.set(
            SecureSettingsStore.MOBILE_API_CONNECTED,
            "connected",
        )


@home.get("/api/mobile/status")
def mobile_api_status_route():

    # Deliberately not loopback-restricted - this is the one endpoint
    # meant to be reached from another device on the network, gated
    # instead by _require_mobile_api_token() (mobile_api_enabled,
    # network_access_enabled, and a persistent bearer token all
    # required together). host_guard.py's Host-header check still
    # runs ahead of this like every other route.
    _require_mobile_api_token()

    profile = setup_profile_manager.snapshot()

    response = jsonify(
        {
            "app": "StreamGaffer",
            "player": profile["media"]["playback"].get("player", ""),
            "runtime_instance_id": runtime_instance_id,
            "now_playing": now_playing_status.get(),
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/restart")
def mobile_api_restart_route():

    # Same underlying mechanism as the desktop Setup page's own restart
    # control (/setup/restart) - just gated by the mobile bearer token
    # instead of the desktop session token, so a stuck instance can be
    # recovered from the phone without walking to the PC.
    _require_mobile_api_token()

    # Same as the desktop restart: the open window reloads itself once
    # StreamGaffer is back, so it is left open.
    keep_window_through_restart()
    spawn_restart_helper()
    schedule_runtime_stop()

    response = jsonify(
        {
            "status": "restarting",
            "previous_instance": runtime_instance_id,
            "message": (
                "StreamGaffer is restarting. This can take up to "
                "fifteen seconds."
            ),
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/api/mobile/cinema-state")
def mobile_api_cinema_state_route():

    # Same read-only observation the desktop homepage's live poll
    # already shows in plain view - no additional redaction needed,
    # just the mobile bearer-token gate instead of the desktop's
    # implicit local-network trust.
    _require_mobile_api_token()

    response = jsonify(cinema_state_monitor.get())
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _confirmed_status_payload():

    # "What StreamGaffer confirmed" - the same OutputSignalReadModel
    # verdict already shown per playback-history entry, but for the
    # session currently playing (history_store.current), refreshed
    # live as the receiver is re-observed during playback. Not a
    # second detection path - just exposing state this process
    # already keeps up to date for itself. Shared by the mobile route
    # and the desktop remote-control page - same underlying state,
    # different access gate.
    session = history_store.current

    if not isinstance(session, dict):
        return {"active": False}

    output_signal = session.get("output_signal") or (
        OutputSignalReadModel.from_session(session)
    )
    playback = session.get("playback")
    title = (
        playback.get("title")
        if isinstance(playback, dict)
        else None
    )
    # Every playback provider already tags its own PlaybackRequest with
    # a "source" label - real player names ("Kodi", "Jellyfin", "Emby",
    # "mpv", "MPC-BE", "MPC-HC") casefold exactly onto the track-switch
    # controller ids, reused as the validation set directly rather than
    # duplicating that id list here. Stremio uses its own distinct
    # source string ("AIOStreams") since it isn't itself a player - it
    # actually decodes through mpv, same alias the players list already
    # applies. Nuvio ("Nuvio via AIOStreams") is deliberately NOT
    # aliased to mpv here - see the _TRACK_SWITCH_PLAYER_ALIASES
    # comment for why that guess was removed. VLC/PotPlayer/Plex have
    # no track-switch controller at all, so correctly fall through to
    # None too.
    source = (
        playback.get("source")
        if isinstance(playback, dict)
        else None
    )
    casefolded_source = str(source or "").strip().casefold()
    track_switch_id = (
        casefolded_source
        if casefolded_source in _TRACK_SWITCH_CONTROLLERS
        else {"aiostreams": "mpv"}.get(casefolded_source)
    )

    return {
        "active": True,
        "title": title,
        "track_switch_id": track_switch_id,
        **output_signal,
    }


@home.get("/api/mobile/confirmed-status")
def mobile_api_confirmed_status_route():

    _require_mobile_api_token()

    response = jsonify(_confirmed_status_payload())
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/api/mobile/services")
def mobile_api_services_route():

    _require_mobile_api_token()

    response = jsonify(
        {
            "services": [
                {
                    "name": service["name"],
                    "healthy": service["healthy"],
                }
                for service in service_status.get_all()
            ],
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _mobile_history_entry(session):

    # A deliberately small, glanceable shape - the full session record
    # (audio/receiver/display diagnostics, timeline events, raw
    # technical fields) is desktop-only; dumping all of that at the
    # phone would flood the screen with more than anyone glancing at a
    # watch history actually wants.
    playback = session.get("playback") or {}

    # Some providers fall back to the raw filename as the title when
    # they have no proper media title of their own - same cleanup as
    # the "now playing" status (and the same helper), applied per
    # history entry, since the saved record itself was never cleaned
    # up at write time. Found live 2026-10-02: this used to check only
    # for an exact match, so every MPC-HC/MPC-BE entry (bare file name
    # as the title, full path as the filename) still showed raw in the
    # iPhone's recently-watched list.
    title = title_or_cleaned_filename(
        playback.get("title"),
        playback.get("filename"),
    )

    # Only Atmos/DTS:X tracks are "immersive" - a plain track (Dolby
    # Digital, DTS-HD Master Audio, TrueHD, ...) is real audio
    # StreamGaffer already identified, not a gap, so this falls back to
    # the plain codec label rather than showing nothing.
    audio_format = (
        playback.get("immersive_audio")
        or playback.get("audio_codec")
    )

    return {
        "session_id": session.get("session_id"),
        "title": title,
        "resolution": playback.get("resolution"),
        "hdr": playback.get("dynamic_range"),
        "audio_format": audio_format,
        "started_at": session.get("started_at"),
        "duration_seconds": session.get("duration_seconds"),
        "player": playback.get("source"),
    }


@home.get("/api/mobile/history")
def mobile_api_history_route():

    _require_mobile_api_token()

    requested_limit = request.args.get("limit", "15")

    try:
        limit = int(requested_limit)
    except ValueError:
        limit = 15

    limit = max(1, min(limit, 15))

    sessions = history_store.read(limit=limit)

    response = jsonify(
        {
            "sessions": [
                _mobile_history_entry(session)
                for session in sessions
            ],
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/history/<session_id>/delete")
def mobile_api_history_delete_route(session_id):

    _require_mobile_api_token()

    deleted = history_store.delete(session_id)

    if deleted is True:
        response = jsonify(
            {"ok": True, "message": "The history entry was deleted."}
        )
        status_code = 200
    elif deleted is False:
        response = jsonify(
            {
                "ok": False,
                "message": "That history entry no longer exists.",
            }
        )
        status_code = 404
    else:
        response = jsonify(
            {
                "ok": False,
                "message": (
                    "StreamGaffer could not delete that history entry."
                ),
            }
        )
        status_code = 500

    response.status_code = status_code
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/history/clear")
def mobile_api_history_clear_route():

    _require_mobile_api_token()

    deleted_count = history_store.clear()

    if deleted_count is None:
        response = jsonify(
            {
                "ok": False,
                "message": "StreamGaffer could not clear playback history.",
            }
        )
        status_code = 500
    else:
        response = jsonify(
            {
                "ok": True,
                "deleted_count": deleted_count,
                "message": (
                    "Playback history is already empty."
                    if deleted_count == 0
                    else f"Deleted {deleted_count} playback history entries."
                ),
            }
        )
        status_code = 200

    response.status_code = status_code
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


# Only these three controllers' now_playing() has a real, meaningful
# timeout to override here - mpv is a local named pipe (no network
# timeout at all), and MPC-HC/MPC-BE's own web interfaces are always
# loopback and already use a short, fixed REQUEST_TIMEOUT by default
# (0.5s - MPC-BE's old 3.0s was found live 2026-10-02 to be one of
# several contributors to an ~8s Quick Launch load, fixed at the
# source in MpcBeController itself rather than here). Kodi/Jellyfin/
# Emby can each have a genuinely slow/unreachable user-configured
# host, so their own now_playing() needs the same short override the
# catalog's other hot-path checks already use.
_PLAYING_CHECK_TIMEOUT_IDS = {"kodi", "jellyfin", "emby", "vlc", "plex"}
_PLAYING_CHECK_TIMEOUT_SECONDS = 0.5


# Players that can pause or stop but cannot switch tracks (VLC, Plex)
# have no entry in _TRACK_SWITCH_CONTROLLERS, so the catalog's
# "playing" field could never come true for them and the phone kept
# their Pause/Stop greyed out (Richard, 2026-10-10). Their own
# now_playing() answers the same question.
_PLAYING_CHECK_CONTROLLERS = {
    "vlc": lambda: vlc_controller,
    "plex": lambda: plex_controller,
}


def _player_has_active_session(track_switch_id):
    # Backs the catalog's "playing" field - whether this player has
    # something genuinely loaded and playing right now, not just
    # whether the app itself is reachable/open. Reuses whichever
    # controller track_switch_id already resolved to, since every
    # entry in _TRACK_SWITCH_CONTROLLERS already has a real
    # now_playing() that returns None when idle - the same check
    # tracks()/pause/stop already rely on to refuse cleanly.

    if not track_switch_id:
        return False

    controller_factory = (
        _TRACK_SWITCH_CONTROLLERS.get(track_switch_id)
        or _PLAYING_CHECK_CONTROLLERS.get(track_switch_id)
    )

    if controller_factory is None:
        return False

    try:
        controller = controller_factory()

        if track_switch_id in _PLAYING_CHECK_TIMEOUT_IDS:
            return (
                controller.now_playing(
                    timeout=_PLAYING_CHECK_TIMEOUT_SECONDS
                )
                is not None
            )

        return controller.now_playing() is not None
    except Exception:
        return False


def _kodi_catalog_row():

    # Kodi is a hybrid, not a plain locally-launchable app the way
    # MPC-HC/Stremio are - StreamGaffer only ever controls it over its
    # own JSON-RPC API (a saved host/IP), and can only START it when
    # that host happens to be this same PC (see
    # KodiController.can_launch_locally()). That mismatch is why it
    # was never a fit for player_capability_registry (the "one local
    # exe, launch it or don't" system behind home.html's own
    # Launch-a-player row) - same reason VLC/PotPlayer/mpv have no
    # homepage launch card either. Built as its own catalog row here
    # instead, purely for the mobile apps' player list - Richard asked
    # directly 2026-10-02 ("do we have a button for kodi in the app?")
    # and the honest answer was no, because Kodi was never a row in
    # this catalog at all, even though _TRACK_SWITCH_CONTROLLERS/
    # _PAUSE_CONTROLLERS/_STOP_CONTROLLERS already had real "kodi"
    # entries waiting to be reached. No row is returned until Kodi is
    # actually configured, matching how a mobile client would have
    # nothing useful to show for it before then.
    if not kodi_controller.is_configured():
        return None

    # A short timeout AND a short cache, not a live probe on every
    # single poll - found live 2026-10-02 in two stages. First: the
    # mobile apps poll /api/mobile/players every few seconds, and a
    # slow/unreachable Kodi was adding KodiController's own full 3s
    # REQUEST_TIMEOUT (meant for user-triggered actions like Setup's
    # test-connection button) to every single poll, eventually
    # tripping Android's own 10s client timeout. Fixed by passing a
    # short 0.5s timeout instead, matching MPC-HC's own status(). But
    # confirmed still live against Richard's real setup afterwards:
    # even with every individual probe correctly bounded at ~0.5s
    # (timed directly against his actual configured, genuinely-
    # unreachable host), the mobile app fires bursts of 20-30+
    # concurrent /api/mobile/players requests at once - each one
    # independently re-probing Kodi piles up real aggregate blocking
    # I/O under that burst, pushing some of those concurrent requests
    # past the client's 10s timeout even though no single probe ever
    # ran long. cached_is_reachable() collapses a whole burst down to
    # roughly one real probe per 2-second window - see its own
    # docstring and _reachability_cache's comment. can_launch_locally()
    # below only does fast, local filesystem/process checks - no
    # network call, so it needs no caching of its own.
    reachable = kodi_controller.cached_is_reachable(timeout=0.5)

    return {
        "id": "kodi",
        "name": "Kodi",
        "available": True,
        # True only while Kodi genuinely needs launching (not already
        # reachable) AND StreamGaffer could plausibly be the one to do
        # it (configured host is this PC, and a local Kodi install was
        # found or is already running) - iOS caught live 2026-10-02
        # (046) that this used to just mean "reachable", which told
        # clients a launch tap was always safe when it could only
        # fail. Real local launch added the same day, Richard's own
        # ask, once he confirmed his Kodi runs on this same PC.
        "can_open": (
            not reachable and kodi_controller.can_launch_locally()
        ),
        "running": reachable,
    }


def _players_catalog_with_track_switch_ids():

    # Shared by the mobile route and the desktop remote-control page -
    # same underlying catalog call, different access gate.
    catalog = player_capability_registry.public_catalog()

    kodi_row = _kodi_catalog_row()

    if kodi_row is not None:
        catalog.append(kodi_row)

    for player in catalog:
        if player["id"] == "stremio":
            alias = _stremio_track_switch_alias()
        else:
            alias = _TRACK_SWITCH_PLAYER_ALIASES.get(
                player["id"], player["id"]
            )
        player["track_switch_id"] = (
            alias if alias in _TRACK_SWITCH_CONTROLLERS else None
        )
        # Same alias fact as track_switch_id above - pausing Stremio
        # means pausing whichever external player it's actually using,
        # the same id the client already uses for Stremio's tracks.
        player["pause_id"] = (
            alias if alias in _PAUSE_CONTROLLERS else None
        )
        # NOT the same alias as track_switch_id/pause_id above - Stremio
        # is the one case where they genuinely differ. Stremio plays
        # through whichever external player it's configured for, but
        # Stremio itself is what gets stopped - stopping "mpv" (or
        # whichever player) directly would do nothing useful, so stop
        # has its own alias dict that leaves Stremio as itself and only
        # redirects Jellyfin Media Player/Emby Theater to their session
        # controller, same as the other two ids.
        stop_alias = _STOP_PLAYER_ALIASES.get(
            player["id"], player["id"]
        )
        player["stop_id"] = (
            stop_alias if stop_alias in _STOP_CONTROLLERS else None
        )
        # Tells clients what stop_id actually does, so none of them
        # has to hardcode its own list of which players it's safe to
        # tap without a confirmation - see _STOP_KINDS above.
        player["stop_kind"] = (
            _STOP_KINDS.get(player["stop_id"])
            if player["stop_id"]
            else None
        )
        # Same id as stop_id above (not track_switch_id/pause_id's
        # alias) - only Stremio has a soft_stop_id at all now (see
        # _SOFT_STOP_CONTROLLERS below for why MPC-HC lost its own
        # standalone entry). stremio_controller.stop_playback() knows
        # how to end a title properly - closing whichever external
        # player is configured, then bringing Stremio's own window
        # back to front. Jellyfin/Emby's existing stop_id is already a
        # real soft stop, so they don't need a separate entry here.
        player["soft_stop_id"] = (
            stop_alias if stop_alias in _SOFT_STOP_CONTROLLERS else None
        )
        # The reverse situation from soft_stop_id above: Jellyfin Media
        # Player/Emby Theater's own stop_id (via the alias redirect) is
        # already a soft stop - ends the stream, leaves the app open -
        # so there was never a way to close the GUI client itself at
        # all. close_id is keyed on the catalog's own real id directly
        # (not the alias), since it closes the launchable client window
        # - "jellyfin"/"emby" (the session controllers) have no window
        # of their own to close. Richard's own ask 2026-10-01: give
        # Jellyfin/Emby the same Pause/Stop/Close three-button shape
        # Stremio already has.
        player["close_id"] = (
            player["id"] if player["id"] in _CLOSE_CONTROLLERS else None
        )
        # Where the phone's D-pad goes - see _NAVIGATE_CONTROLLERS.
        player["navigate_id"] = _NAVIGATE_PLAYER_ALIASES.get(
            player["id"], _NAVIGATE_KEYBOARD_ID
        )

    # Richard's own ask 2026-10-01: Play/Pause/Stop in the mobile apps
    # should stay disabled until something is genuinely playing, not
    # just whenever the app itself is open - "running" above only
    # means MPC-HC/mpv/etc. is reachable, which is true the moment it
    # launches, well before (or after) anything is actually loaded.
    # This calls the same controller track_switch_id already resolved
    # to and asks it directly, rather than guessing from "running"
    # alone.
    #
    # Done for every row at once, not one after another - found live
    # 2026-10-02 that even with each individual check's own timeout
    # already bounded (see KodiController.now_playing()'s own
    # docstring and the matching fix for Jellyfin/Emby/MPC-BE), doing
    # them serially still added up to several real seconds of Quick
    # Launch load time whenever several players were simultaneously
    # unreachable - the normal case when only one or two are actually
    # in use.
    if catalog:
        with ThreadPoolExecutor(max_workers=len(catalog)) as executor:
            playing_results = executor.map(
                _player_has_active_session,
                [
                    player["track_switch_id"] or player["pause_id"]
                    for player in catalog
                ],
            )

        for player, playing in zip(catalog, playing_results):
            player["playing"] = playing

    return catalog


@home.get("/api/mobile/players")
def mobile_api_players_route():

    _require_mobile_api_token()

    remote_control = _mobile_remote_control_enabled()
    players = _players_catalog_with_track_switch_ids()

    if not remote_control:
        # With Setup's remote-control switch off there is nowhere for
        # a D-pad press to go, so every row says so the same way it
        # always has for "not supported": a null navigate_id.
        for player in players:
            player["navigate_id"] = None

    response = jsonify(
        {
            "players": players,
            # Also covers the touchpad (/api/mobile/pointer), which
            # has no per-player id to null out.
            "remote_control_enabled": remote_control,
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/players/<player_id>/launch")
def mobile_api_player_launch_route(player_id):

    _require_mobile_api_token()

    try:
        result = player_capability_registry.launch(player_id)
    except KeyError:
        # Kodi isn't registered in player_capability_registry at all
        # (see _kodi_catalog_row()'s own comment for why) - this is
        # its own, separate fallback rather than a real registry
        # entry, so launching it still goes through
        # KodiController.launch() directly, with its own
        # can_launch_locally() safety check already baked in.
        controller_factory = _LAUNCH_CONTROLLERS.get(player_id)

        if controller_factory is None:
            response = jsonify(
                {"error": "That player is not available to launch."}
            )
            response.status_code = 404
            response.headers["Cache-Control"] = "no-store, max-age=0"
            return response

        result = controller_factory().launch()

    response = jsonify(result)
    response.status_code = 200 if result.get("ok") else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/players/<player_id>/stop")
def mobile_api_player_stop_route(player_id):

    _require_mobile_api_token()

    # Deliberately an allow-list, enforced here rather than left to the
    # client - each player only joins once its own stop/close behavior
    # has actually been reasoned through or tested live, not assumed to
    # match another player's. Stremio: streamed debrid content barely
    # resumes reliably even on a graceful stop (the streaming URL
    # itself regenerates each session). MPC-HC/MPC-BE: close() sends
    # WM_CLOSE (the same message the titlebar X button sends), never a
    # hard kill - corrected 2026-10-01 after Richard found a genuine
    # hard kill, and MPC-HC's own ID_PLAY_STOP command, both reset a
    # file's saved resume position to 0 rather than preserving it; only
    # MPC-HC's WM_CLOSE path is confirmed live to preserve it, MPC-BE's
    # identical mechanism is not yet separately confirmed. Jellyfin and
    # Emby: close() sends the player's own native stop command through
    # the server, the same thing pressing Stop in the app does - not a
    # hard kill at all, so the usual resume-position question doesn't
    # really apply, but neither is confirmed live yet against a real
    # session - built matching the real documented session-command API
    # shape already used for track switching, same caution as that
    # (Emby's own track-switch shape was found live to need a different
    # command family than its docs describe, despite looking identical
    # to Jellyfin's on paper - see EmbyController._send_track_command).
    # Kodi: close() sends Kodi's own documented Player.Stop ("Stops
    # playback") - confirmed 2026-10-02 against Kodi's official
    # JSON-RPC API v13 docs, the one player controller here with a
    # genuinely official, stable remote-control API rather than a
    # reverse-engineered one. Not yet live-confirmed against a real
    # Kodi session. Nuvio has its own separate, still-untested resume
    # behavior and stays refused with a clear error rather than
    # silently doing nothing, so this
    # boundary can't be bypassed by a client that forgets to check.
    # (Allow-list itself now lives in _STOP_CONTROLLERS, shared with
    # the catalog's stop_id field.)
    controller_factory = _STOP_CONTROLLERS.get(player_id)

    if controller_factory is None:
        response = jsonify(
            {
                "error": (
                    "Stopping this player remotely isn't supported yet."
                )
            }
        )
        response.status_code = 404
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    result = controller_factory().close()

    response = jsonify(result)
    response.status_code = 200 if result.get("ok") else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


# Track switching acts on the player actually doing the decoding, not on
# where the stream came from - a Nuvio or AIOStreams title plays out
# through this same mpv controller, so it is never listed separately
# here. Only players with a real, source/docs-confirmed track-switch
# command reach this dict; anything else is refused with a clear error
# rather than silently doing nothing.
_TRACK_SWITCH_CONTROLLERS = {
    "mpv": lambda: mpv_controller,
    "mpc-hc": lambda: mpc_hc_controller,
    "mpc-be": lambda: mpc_be_controller,
    "kodi": lambda: kodi_controller,
    "jellyfin": lambda: jellyfin_controller,
    "emby": lambda: emby_controller,
}

# Stremio doesn't decode anything itself - it plays out through
# whichever external player its own settings are configured to use.
# mpv is overwhelmingly the common case (Stremio's own default), so it
# stays the fallback, but it's a setting a user can change inside
# Stremio itself - StreamGaffer has no way to read or write that
# setting, so it can only be told via Setup's own "Stremio's external
# player" choice (STREMIO_EXTERNAL_PLAYER_CHOICES below), not assumed.
# Richard raised this live 2026-10-01 after a genuinely unrelated
# Windows file-association change that night made it look like a
# StreamGaffer bug - it wasn't, but the underlying gap (StreamGaffer
# would have silently tried to control the wrong player if Stremio's
# own external-player setting were ever something other than mpv) was
# real, so this isn't a hardcoded alias - see
# _stremio_track_switch_alias() below.
#
# Nuvio is deliberately NOT aliased here. docs/nuvio.md describes an
# "optional, advanced MPV path" for Nuvio Desktop - optional, not
# confirmed on, so assuming every Nuvio session plays through the same
# mpv pipe Stremio uses is a real guess, not a documented fact the way
# Stremio's is. Live-reported 2026-09-29: aliasing nuvio -> mpv here
# produced "No active session was found for this player" when Richard
# tried switching tracks during real Nuvio playback - removed rather
# than left as a guess that fails silently-looking-like-a-bug. If
# Nuvio's mpv path is ever confirmed (e.g. Richard's Nuvio settings
# show the advanced MPV path enabled, and this is live-verified against
# a real session), re-add "nuvio": "mpv" here with that confirmation
# noted.
#
# Jellyfin Media Player and Emby Theater are the same shape again: the
# catalog's launchable id is the installed GUI client
# ("jellyfin-media-player"/"emby-theater"), but playback itself is
# detected and controlled through the server's own Sessions API, whose
# controllers are keyed "jellyfin"/"emby" - the same ids the mobile
# stop/pause/track-switch routes actually dispatch on. Without these
# two entries, track_switch_id/pause_id/stop_id all come back null for
# the real running catalog rows and none of those controls are
# reachable - found live 2026-10-01 (Richard: Jellyfin Media Player
# stayed "Running" with no Stop button at all).
_TRACK_SWITCH_PLAYER_ALIASES = {
    "jellyfin-media-player": "jellyfin",
    "emby-theater": "emby",
}

# The only external players Setup offers for Stremio - each one also
# needs a real entry in _TRACK_SWITCH_CONTROLLERS/_PAUSE_CONTROLLERS to
# actually be reachable once chosen. MPC-BE has no pause command
# confirmed yet, so choosing it still leaves pause_id null - honest
# about what's actually controllable, not a broken promise. Imported
# from app.stremio_external_player (shared with setup_profile.py's own
# validation and StremioController's _configured_external_player())
# rather than defined here - found live 2026-10-01 that this value
# silently defined-but-separately-duplicated across files is exactly
# how Richard's saved Setup choice got dropped on every save: Setup's
# own canonical field list in setup_profile.py never knew this field
# existed at all.


def _stremio_track_switch_alias():

    try:
        playback = (
            local_configuration.read("media").get("playback") or {}
        )
        configured = str(
            playback.get("stremio_external_player") or ""
        ).strip()
    except Exception:
        configured = ""

    return (
        configured
        if configured in STREMIO_EXTERNAL_PLAYER_CHOICES
        else STREMIO_EXTERNAL_PLAYER_DEFAULT
    )


def _validated_stremio_external_player(submitted):

    value = str(submitted or "").strip()

    return (
        value
        if value in STREMIO_EXTERNAL_PLAYER_CHOICES
        else STREMIO_EXTERNAL_PLAYER_DEFAULT
    )

# Pause is a single toggle button on the mobile side, not separate
# pause/resume buttons - each controller's toggle_pause() decides
# whether to pause or resume based on the player's own current state
# (mpv/Kodi/MPC-HC/MPC-BE have a real native toggle command; Jellyfin/
# Emby check their session's own reported PlayState.IsPaused first).
# Only players with a real, confirmed pause/toggle command reach this
# dict, same allow-list principle as track switching and stop above -
# VLC is a real candidate too but needs its own command confirmed
# first, not assumed from this shape. MPC-HC's own ID_PLAY_PLAYPAUSE
# (889) confirmed live 2026-10-01 - see
# MpcHcController.PLAY_PAUSE_TOGGLE_COMMAND for the full story,
# including the wrong id (902) tried first. MPC-BE's own 889 is read
# from its own real source (not assumed identical to MPC-HC just
# because the products share heritage) but NOT yet live-confirmed the
# same way - see MpcBeController.PLAY_PAUSE_TOGGLE_COMMAND. Emby's own
# Pause/Unpause is modelled on its documented Playstate command family
# (the same one its own close()/Stop already uses), also not yet
# live-confirmed - see EmbyController.toggle_pause().
_PAUSE_CONTROLLERS = {
    "mpv": lambda: mpv_controller,
    "kodi": lambda: kodi_controller,
    "jellyfin": lambda: jellyfin_controller,
    "mpc-hc": lambda: mpc_hc_controller,
    "mpc-be": lambda: mpc_be_controller,
    "emby": lambda: emby_controller,
    # VLC's own web interface has a pause command. Plex's desktop app
    # has none, so it gets the keyboard's Play/Pause media key.
    "vlc": lambda: vlc_controller,
    "plex": lambda: _PlexMediaKeys(),
}

# The phone's D-pad (up/down/left/right/select/back) for moving
# around a player's own menus - asked for by the Android session via
# Richard, 2026-10-03. Kodi has real menu-navigation commands of its
# own and uses them, which also works for a Kodi on another device.
# Nothing else does, so every other row gets "pc": the same six keys
# pressed on this PC's own keyboard, which reach whichever window is
# in front - what a person at the keyboard would do.
_NAVIGATE_KEYBOARD_ID = "pc"
#
# Stremio gets its own id because one of the six means something
# different there: its "go back a page" key is Backspace, not Escape
# (see StremioNavigator). Same keyboard, one key swapped.
_NAVIGATE_PLAYER_ALIASES = {
    "kodi": "kodi",
    "stremio": "stremio",
}
_NAVIGATE_CONTROLLERS = {
    "kodi": lambda: kodi_controller,
    "stremio": lambda: stremio_navigator,
    _NAVIGATE_KEYBOARD_ID: lambda: pc_input,
}
_NAVIGATE_DIRECTIONS = PC_INPUT_DIRECTIONS

# Kodi's own launch fallback for mobile_api_player_launch_route, used
# only when player_capability_registry.launch() doesn't recognise the
# id - Kodi was deliberately never registered there (see
# _kodi_catalog_row()'s own comment), so this is its own small
# allow-list rather than a real registry entry. KodiController.launch()
# already refuses on its own (via can_launch_locally()) when the
# configured host isn't this PC, so nothing further needs checking
# here before dispatching.
_LAUNCH_CONTROLLERS = {
    "kodi": lambda: kodi_controller,
}

# Same allow-list principle as track switching and pause above, now
# backing both the stop route's dispatch and the catalog's stop_id
# field - see the stop route's own comment for why each of these is
# actually safe to stop remotely (not all the same way - see
# _STOP_KINDS right below). mpc-be's own close() uses the identical
# WM_CLOSE mechanism MPC-HC's does - see MpcBeController.close() for
# what is and isn't yet live-confirmed about it.
class _PlexMediaKeys:
    """Plex's desktop app has no remote interface, so Pause and Stop are
    the keyboard's media keys, and Exit (close_id) still closes it.
    Windows hands a media key to whichever app owns the media session -
    Spotify, a browser tab - so the key is only sent while Plex itself
    says it is playing on this PC."""

    NOT_PLAYING = {"ok": False, "message": "Plex is not playing."}

    @staticmethod
    def _is_playing():
        try:
            return plex_controller.now_playing(timeout=0.5) is not None
        except Exception:
            return False

    def toggle_pause(self):
        return self._is_playing() and bool(media_key_pauser.toggle_pause())

    def close(self):
        if not self._is_playing():
            return dict(self.NOT_PLAYING)

        return media_key_pauser.stop_playback()


class _VlcStopper:
    """VLC's stop button ends the film and leaves VLC open; the Exit
    button (close_id) is what closes it."""

    def close(self):
        return vlc_controller.stop_playback()


_STOP_CONTROLLERS = {
    "stremio": lambda: stremio_controller,
    "mpc-hc": lambda: mpc_hc_controller,
    "mpc-be": lambda: mpc_be_controller,
    "kodi": lambda: kodi_controller,
    "jellyfin": lambda: jellyfin_controller,
    "emby": lambda: emby_controller,
    "vlc": lambda: _VlcStopper(),
    "plex": lambda: _PlexMediaKeys(),
}

# Both the Android and iOS peer sessions independently proposed this
# exact field 2026-10-01, after each had to hardcode their own guess
# at which stop_id values are destructive - the same kind of mismatch
# that caused tonight's whole MPC-HC resume-position bug. "close"
# means the whole app closes (Stremio/MPC-HC/MPC-BE's stop_id); "stop"
# means only playback ends, the app/client stays open (Jellyfin/Emby's
# existing stop_id, their real native Sessions/Playing/Stop command).
# One source of truth here instead of three apps each guessing.
_STOP_KINDS = {
    "stremio": "close",
    "mpc-hc": "close",
    "mpc-be": "close",
    "kodi": "stop",
    "jellyfin": "stop",
    "emby": "stop",
    "vlc": "stop",
    "plex": "stop",
}

# Deliberately its own dict, not a reuse of _TRACK_SWITCH_PLAYER_ALIASES
# - see the stop_id comment in _players_catalog_with_track_switch_ids()
# for why Stremio can't share that alias here (it maps to "mpv" for
# track-switch/pause, but Stremio stops itself, not mpv).
_STOP_PLAYER_ALIASES = {
    "jellyfin-media-player": "jellyfin",
    "emby-theater": "emby",
}

# Keeps Stremio open rather than closing it too, distinct from
# _STOP_CONTROLLERS above. Richard asked for this directly 2026-10-01:
# Stremio's own "Stop" was really a hard close, with no way to just
# end a title and pick something else without leaving Stremio
# entirely. Jellyfin/Emby already don't have this problem - their
# existing stop_id IS a real soft stop (the native Sessions/Playing/
# Stop command), so neither needs a separate entry here. MPC-HC has no
# standalone entry here either - its own ID_PLAY_STOP (890) was
# confirmed live 2026-10-01 to genuinely stop playback, but Richard
# separately found it resets a file's saved resume position to 0
# rather than preserving it, so it's not offered as a selectable
# action at all (see MpcHcController's own comments). Stremio's
# stop_playback() below is different: it actually closes whichever
# external player is configured (mpv/MPC-HC/MPC-BE) via that player's
# own close(), the same WM_CLOSE-based close each one's own standalone
# Stop button now uses - which Richard confirmed live 2026-10-01
# genuinely preserves resume position for MPC-HC, unlike a hard kill
# or ID_PLAY_STOP (MPC-BE's own close() uses the identical mechanism,
# not yet separately confirmed the same way). See stop_playback()'s
# own docstring for the full story.
_SOFT_STOP_CONTROLLERS = {
    "stremio": lambda: stremio_controller,
}

# Jellyfin Media Player/Emby Theater's own stop_id (above, via the
# alias redirect) already ends the stream - this is the missing third
# action: fully closing the GUI client itself, which neither has ever
# had a way to do. Keyed on the catalog's own real id directly, not an
# alias, since it closes the launchable client's window -
# "jellyfin"/"emby" (the session controllers) are server API clients
# with no window of their own to close. Richard's own ask 2026-10-01:
# give Jellyfin/Emby the same Pause/Stop/Close three-button shape
# Stremio already has. Not yet live-confirmed - see
# DesktopClientLauncher.close()'s own docstring.
class _KodiAppCloser:
    """Kodi's own close() only stops the film (its stop_id). The Exit
    button needs the whole app closed, which is Application.Quit."""

    def close(self):
        return kodi_controller.quit_application()


_CLOSE_CONTROLLERS = {
    "jellyfin-media-player": lambda: jellyfin_media_player,
    "emby-theater": lambda: emby_theater,
    "kodi": lambda: _KodiAppCloser(),
    # Plex's and VLC's own desktop windows. Plex's server and VLC's web
    # interface have no stop/close of their own wired up yet, so the phone
    # gets Launch and Exit for these two.
    "plex": lambda: plex_desktop,
    "vlc": lambda: vlc_desktop,
}


def _dispatch_track_switch(player_id, method_name):

    controller_factory = _TRACK_SWITCH_CONTROLLERS.get(player_id)

    if controller_factory is None:
        response = jsonify(
            {
                "error": (
                    "Switching tracks on this player isn't supported yet."
                )
            }
        )
        response.status_code = 404
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    payload = request.get_json(silent=True) or {}

    if "index" not in payload:
        response = jsonify({"error": "index is required."})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    controller = controller_factory()
    ok = bool(
        getattr(controller, method_name)(payload.get("index"))
    )

    response = jsonify({"ok": ok})
    response.status_code = 200 if ok else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/players/<player_id>/audio-track")
def mobile_api_player_audio_track_route(player_id):

    _require_mobile_api_token()

    return _dispatch_track_switch(player_id, "set_audio_track")


@home.post("/api/mobile/players/<player_id>/subtitle-track")
def mobile_api_player_subtitle_track_route(player_id):

    _require_mobile_api_token()

    return _dispatch_track_switch(player_id, "set_subtitle_track")


@home.post("/api/mobile/players/<player_id>/pause")
def mobile_api_player_pause_route(player_id):

    _require_mobile_api_token()

    controller_factory = _PAUSE_CONTROLLERS.get(player_id)

    if controller_factory is None:
        response = jsonify(
            {"error": "Pausing this player isn't supported yet."}
        )
        response.status_code = 404
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    controller = controller_factory()
    ok = bool(controller.toggle_pause())

    response = jsonify({"ok": ok})
    response.status_code = 200 if ok else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _mobile_json(payload, status=200):

    response = jsonify(payload)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _mobile_remote_control_enabled():
    # Setup's own switch for the D-pad and touchpad, separate from
    # (and on top of) allowing the mobile app at all - see
    # setup_profile.py. Anything unreadable counts as off.

    try:
        playback = setup_profile_manager.snapshot()["media"]["playback"]
        return playback.get("mobile_remote_control_enabled") is True
    except Exception:
        return False


def _mobile_remote_control_refusal():

    return _mobile_json(
        {
            "ok": False,
            "code": "remote_control_disabled",
            "error": (
                "Basic controls only. Full control can be turned on "
                "in StreamGaffer's Setup on your PC."
            ),
        },
        403,
    )


@home.post("/api/mobile/players/<player_id>/navigate")
def mobile_api_player_navigate_route(player_id):

    _require_mobile_api_token()

    if not _mobile_remote_control_enabled():
        return _mobile_remote_control_refusal()

    controller_factory = _NAVIGATE_CONTROLLERS.get(player_id)

    if controller_factory is None:
        return _mobile_json(
            {"error": "Navigating this player isn't supported yet."},
            404,
        )

    payload = request.get_json(silent=True) or {}
    direction = payload.get("direction")

    if (
        not isinstance(direction, str)
        or direction not in _NAVIGATE_DIRECTIONS
    ):
        return _mobile_json(
            {
                "error": (
                    "direction must be one of: "
                    + ", ".join(sorted(_NAVIGATE_DIRECTIONS))
                    + "."
                )
            },
            400,
        )

    ok = bool(controller_factory().navigate(direction))

    return _mobile_json({"ok": ok}, 200 if ok else 409)


@home.post("/api/mobile/pointer")
def mobile_api_pointer_route():
    # The phone as a touchpad for this PC's screen - see
    # app/pc_input.py for what it can and deliberately cannot do.

    _require_mobile_api_token()

    if not _mobile_remote_control_enabled():
        return _mobile_remote_control_refusal()

    payload = request.get_json(silent=True) or {}
    action = payload.get("action")

    if action == "move":
        ok = pc_input.move(payload.get("dx"), payload.get("dy"))
    elif action == "click":
        ok = pc_input.click(payload.get("button", "left"))
    elif action == "scroll":
        ok = pc_input.scroll(payload.get("amount"))
    else:
        return _mobile_json(
            {"error": "action must be one of: click, move, scroll."},
            400,
        )

    # A refused move/click/scroll is the request's own fault (a
    # missing or non-numeric value, an unknown button), not the PC's.
    return _mobile_json({"ok": bool(ok)}, 200 if ok else 400)


@home.post("/api/mobile/players/<player_id>/soft-stop")
def mobile_api_player_soft_stop_route(player_id):
    # Ends the current title without closing Stremio itself - see
    # _SOFT_STOP_CONTROLLERS above for the full story of what this
    # does and doesn't close.

    _require_mobile_api_token()

    controller_factory = _SOFT_STOP_CONTROLLERS.get(player_id)

    if controller_factory is None:
        response = jsonify(
            {
                "error": (
                    "Stopping just the stream isn't supported yet "
                    "for this player."
                )
            }
        )
        response.status_code = 404
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    result = controller_factory().stop_playback()

    response = jsonify(result)
    response.status_code = 200 if result.get("ok") else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/players/<player_id>/close")
def mobile_api_player_close_route(player_id):
    # Closes the GUI client app itself, for players whose existing
    # stop_id only ends the stream - see _CLOSE_CONTROLLERS above for
    # the full story of what this does and doesn't close.

    _require_mobile_api_token()

    controller_factory = _CLOSE_CONTROLLERS.get(player_id)

    if controller_factory is None:
        response = jsonify(
            {
                "error": (
                    "Closing this player's app isn't supported yet."
                )
            }
        )
        response.status_code = 404
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    result = controller_factory().close()

    response = jsonify(result)
    response.status_code = 200 if result.get("ok") else 409
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _player_tracks_payload(player_id):

    # Shared by the mobile route and the desktop remote-control page -
    # same underlying controller call, different access gate. Returns
    # (status_code, body).
    controller_factory = _TRACK_SWITCH_CONTROLLERS.get(player_id)

    if controller_factory is None:
        return 404, {
            "error": (
                "Listing tracks for this player isn't supported yet."
            )
        }

    controller = controller_factory()
    tracks = controller.tracks()

    if tracks is None:
        return 409, {
            "error": "No active session was found for this player."
        }

    return 200, with_clean_audio_labels(tracks)


@home.get("/api/mobile/players/<player_id>/tracks")
def mobile_api_player_tracks_route(player_id):

    _require_mobile_api_token()

    status_code, payload = _player_tracks_payload(player_id)
    response = jsonify(payload)
    response.status_code = status_code
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/push/register")
def mobile_api_push_register_route():

    _require_mobile_api_token()

    payload = request.get_json(silent=True) or {}
    fcm_token = str(payload.get("fcm_token") or "").strip()
    platform = str(payload.get("platform") or "").strip().lower() or None
    device_id = str(payload.get("device_id") or "").strip() or None

    if not fcm_token:
        response = jsonify(
            {"error": "fcm_token is required."}
        )
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    try:
        push_notifier.register_device(
            fcm_token, platform=platform, device_id=device_id
        )
    except SecureSettingsError as error:
        response = jsonify({"error": str(error)})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify({"registered": True})
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


_MOBILE_NOTIFICATION_KEYS = {
    "receiver_disconnect": (
        SecureSettingsStore.MOBILE_NOTIFY_RECEIVER_DISCONNECT
    ),
    "session_recap": SecureSettingsStore.MOBILE_NOTIFY_SESSION_RECAP,
    "cinema_mismatch": (
        SecureSettingsStore.MOBILE_NOTIFY_CINEMA_MISMATCH
    ),
    "service_unhealthy": (
        SecureSettingsStore.MOBILE_NOTIFY_SERVICE_UNHEALTHY
    ),
    "window_fallback": (
        SecureSettingsStore.MOBILE_NOTIFY_WINDOW_FALLBACK
    ),
}


def _mobile_notification_settings():

    return {
        name: secure_settings_store.get(key) != "off"
        for name, key in _MOBILE_NOTIFICATION_KEYS.items()
    }


@home.get("/api/mobile/settings/notifications")
def mobile_api_notification_settings_route():

    _require_mobile_api_token()

    response = jsonify(_mobile_notification_settings())
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/settings/notifications")
def mobile_api_update_notification_settings_route():

    _require_mobile_api_token()

    payload = request.get_json(silent=True) or {}

    try:
        for name, key in _MOBILE_NOTIFICATION_KEYS.items():
            if name in payload:
                secure_settings_store.set(
                    key, "on" if payload.get(name) else "off"
                )
    except SecureSettingsError as error:
        response = jsonify({"error": str(error)})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify(_mobile_notification_settings())
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/push/test")
def mobile_api_push_test_route():

    _require_mobile_api_token()

    try:
        push_notifier.broadcast(
            "StreamGaffer",
            "This is a test notification from StreamGaffer.",
            notification_type="test",
        )
    except PushNotificationError as error:
        response = jsonify({"error": str(error)})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify({"sent": True})
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/window/fallback-notify")
def window_fallback_notify_route():

    _require_loopback_request()
    _refuse_browser_cross_site_request()

    # Called only by the native desktop window's own separate helper
    # process (app/desktop_window.py) right when it falls back to an
    # ordinary browser tab instead of opening the usual native window -
    # never reachable from the mobile app or any other device. Best
    # effort: a failed or skipped notification must never be treated as
    # an error by the caller, which has already opened the browser
    # fallback regardless by the time this is called.
    if (
        secure_settings_store.get(
            SecureSettingsStore.MOBILE_NOTIFY_WINDOW_FALLBACK
        )
        != "off"
    ):

        try:
            push_notifier.broadcast(
                "StreamGaffer",
                "StreamGaffer opened in your browser instead of its "
                "usual window.",
                notification_type="window_fallback",
            )
        except PushNotificationError:
            pass

    response = jsonify({"acknowledged": True})
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/api/mobile/checkup/status")
def mobile_api_checkup_status_route():

    _require_mobile_api_token()

    snapshot = cinema_checkup.latest()

    if snapshot is None:
        response = jsonify(
            {
                "status": "not_run",
                "label": "Not run yet",
                "generated_at": None,
                "counts": {},
                "checks": [],
            }
        )
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify(
        {
            "status": snapshot["status"],
            "label": snapshot["label"],
            "generated_at": snapshot["generated_at"],
            "counts": snapshot["counts"],
            "checks": snapshot["checks"],
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/checkup/run")
def mobile_api_checkup_run_route():

    _require_mobile_api_token()

    try:
        snapshot = cinema_checkup.run(
            services=service_status.get_all(),
            playback_active=bool(
                audio_guidance_status.get().get("active")
            ),
        )
    except CinemaCheckupError as error:
        response = jsonify({"error": str(error)})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify(
        {
            "status": snapshot["status"],
            "label": snapshot["label"],
            "generated_at": snapshot["generated_at"],
            "counts": snapshot["counts"],
            "checks": snapshot["checks"],
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/checkup/acknowledge")
def mobile_api_checkup_acknowledge_route():

    _require_mobile_api_token()

    try:
        acknowledged = cinema_checkup.acknowledge_notes()
    except CinemaCheckupError as error:
        response = jsonify({"error": str(error)})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify({"acknowledged": acknowledged})
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/diagnostics/export")
def mobile_api_diagnostics_export_route():

    _require_mobile_api_token()

    response = jsonify(
        {"report": _combined_diagnostics_report_text()}
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _normalise_television_power(raw_power):

    # Each TV family reports power in its own native vocabulary (LG's
    # real webOS states like "Active"/"Suspend", Android TV's plain
    # "on"/"off"); Samsung reports none at all. Normalised to the same
    # "on"/"standby" the receiver status route already uses, so the
    # mobile app never needs brand-specific parsing. Anything not
    # recognised is left as None rather than guessed.
    text = str(raw_power or "").strip().lower()

    if not text:
        return None

    if "standby" in text or "suspend" in text or text == "off":
        return "standby"

    if "active" in text or text == "on":
        return "on"

    return None


@home.get("/api/mobile/tv/status")
def mobile_api_tv_status_route():

    _require_mobile_api_token()

    observed = television_manager.observe()

    if observed is None:
        response = jsonify({"configured": False})
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    if not observed.get("available"):
        response = jsonify(
            {
                "configured": True,
                "available": False,
                "error": observed.get("error"),
            }
        )
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    # The model name each adapter already reads from its own TV (LG,
    # Samsung, Android TV, Roku, PJLink), so the phone's pairing screen
    # can say what is paired. Null when the TV doesn't report one -
    # Android asked for exactly this 2026-10-03 (shared-folder note 074).
    model = str(observed.get("model") or "").strip() or None

    response = jsonify(
        {
            "configured": True,
            "available": True,
            "power": _normalise_television_power(
                observed.get("power")
            ),
            "model": model,
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _receiver_status_payload():

    # Shared by the mobile route and the desktop remote-control page -
    # same underlying adapter call, different access gate.
    try:
        adapter = receiver_manager.configured()
    except ReceiverConfigurationError:
        adapter = None

    if adapter is None:
        return {"configured": False}

    try:
        status = adapter.status()
    except (ReceiverUnavailableError, ReceiverControlError) as error:
        return {
            "configured": True,
            "available": False,
            "error": str(error),
        }

    return {
        "configured": True,
        "available": True,
        "power": status.power,
        "muted": status.muted,
        "volume_db": status.volume_db,
        "volume_max_db": status.volume_max_db,
        "selected_input": status.selected_input,
        "sound_mode": status.sound_mode,
        "capabilities": status.capabilities.as_dict(),
    }


@home.get("/api/mobile/receiver/status")
def mobile_api_receiver_status_route():

    _require_mobile_api_token()

    response = jsonify(_receiver_status_payload())
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/receiver/control")
def mobile_api_receiver_control_route():

    _require_mobile_api_token()

    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip()

    if action not in {"power", "mute", "input", "volume"}:
        response = jsonify(
            {
                "error": (
                    "action must be one of: power, mute, input, volume."
                )
            }
        )
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    try:
        adapter = receiver_manager.configured()
    except ReceiverConfigurationError:
        adapter = None

    if adapter is None:
        response = jsonify(
            {"error": "No receiver is configured in Setup."}
        )
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    if action == "power" and not payload.get("value"):
        response = jsonify(
            {
                "error": (
                    "Powering the receiver off from the app is not "
                    "supported - a TV wired through the receiver can "
                    "lose picture entirely, with no way to recover "
                    "remotely. Turn it off at the receiver itself."
                )
            }
        )
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    try:
        if action == "power":
            adapter.set_power(True)
        elif action == "mute":
            adapter.set_muted(bool(payload.get("value")))
        elif action == "volume":
            adapter.set_volume(payload.get("value"))
        else:
            profile = setup_profile_manager.snapshot()
            target_input = str(
                profile["media"]["audio"].get("receiver_input") or ""
            ).strip()

            if not target_input:
                response = jsonify(
                    {
                        "error": (
                            "No cinema input is configured in Setup."
                        )
                    }
                )
                response.status_code = 400
                response.headers["Cache-Control"] = (
                    "no-store, max-age=0"
                )
                return response

            adapter.select_input(target_input)

        status = adapter.status()
    except (ReceiverControlError, ReceiverUnavailableError) as error:
        response = jsonify({"error": str(error)})
        response.status_code = 400
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    response = jsonify(
        {
            "power": status.power,
            "muted": status.muted,
            "volume_db": status.volume_db,
            "volume_max_db": status.volume_max_db,
            "selected_input": status.selected_input,
            "sound_mode": status.sound_mode,
            "capabilities": status.capabilities.as_dict(),
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


# Holds the one adapter instance a mobile-initiated Android TV pairing
# is in progress on, between the start and complete calls - the
# adapter's own live queues/thread must be reused, not rebuilt, so
# this can't just be re-derived from the request each time. Same
# single-global-slot shape as TelevisionManager._pairing_adapter,
# deliberately kept separate from it: that one always pairs whatever
# television is already saved in Setup, while this one pairs a TV the
# phone names on the spot, which usually isn't saved yet.
_mobile_tv_pairing_adapter = None

# Exact strings TelevisionPairingError/TelevisionConfigurationError
# raise from app/televisions/android_tv.py - mapped to stable codes so
# the mobile app can tell wrong-PIN apart from unreachable apart from
# timeout, rather than pattern-matching English prose.
_TV_PAIRING_ERROR_CODES = {
    "A pairing attempt is already in progress.": "already_pairing",
    "The Android TV did not start pairing in time.": "start_timeout",
    "Could not reach the Android TV to start pairing.": "unreachable",
    "Start pairing again before entering the code.": "not_started",
    "That pairing code was not accepted.": "invalid_pin",
    "Pairing timed out waiting for a code.": "tv_timeout",
    "The Android TV did not respond to the pairing code in time.": (
        "response_timeout"
    ),
    "The Android TV pairing request did not complete.": (
        "connection_error"
    ),
    # LG webOS (app/televisions/lg_webos.py) and Samsung Tizen
    # (app/televisions/samsung_tizen.py) - both a single blocking
    # pair() call, no typed code, so these are all raised from one
    # request rather than split across start/complete like Android TV.
    "The LG television did not answer StreamGaffer's read-only connection.": (
        "unreachable"
    ),
    "The LG television did not approve StreamGaffer's read-only monitor.": (
        "declined"
    ),
    "The LG television pairing request did not complete.": (
        "connection_error"
    ),
    "The Samsung television did not answer StreamGaffer's read-only connection.": (
        "unreachable"
    ),
    "The Samsung television did not respond in time.": "tv_timeout",
    "The Samsung television closed the connection.": "connection_error",
    "The Samsung television declined StreamGaffer's pairing request.": (
        "declined"
    ),
    "The Samsung television did not send a valid pairing token.": (
        "connection_error"
    ),
    "The Samsung television pairing request did not complete.": (
        "connection_error"
    ),
}


def _mobile_tv_adapters():

    # The mobile pairing relay only offers brands that are actually
    # physically verified (see docs/televisions.md) - not every adapter
    # TelevisionManager knows about (e.g. Roku, Vizio, PJLink are
    # desktop Setup-only for now). Read the module-level names rather
    # than capturing the classes at import time, so tests can swap
    # routes.AndroidTVTelevision etc. for a fake the same way the rest
    # of this module already does.
    return {
        AndroidTVTelevision.adapter_id: AndroidTVTelevision,
        LGWebOSTelevision.adapter_id: LGWebOSTelevision,
        SamsungTizenTelevision.adapter_id: SamsungTizenTelevision,
    }


def _tv_pairing_error_response(error, status_code=502, error_code=None):

    message = str(error)

    response = jsonify(
        {
            "error_code": (
                error_code
                or _TV_PAIRING_ERROR_CODES.get(message, "pairing_failed")
            ),
            "error": message,
        }
    )
    response.status_code = status_code
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def _save_paired_television(adapter, credentials):

    television_manager.secure_settings.set(
        adapter.SECURE_SETTINGS_KEY, credentials
    )

    profile = setup_profile_manager.snapshot()
    profile["media"]["display"]["television_adapter"] = adapter.adapter_id
    profile["media"]["display"]["television_host"] = adapter.host
    setup_profile_manager.save(
        profile,
        mark_complete=setup_profile_manager.completed(),
    )


@home.post("/api/mobile/tv-pairing/start")
def mobile_api_tv_pairing_start_route():

    _require_mobile_api_token()

    global _mobile_tv_pairing_adapter

    payload = request.get_json(silent=True) or {}
    tv_ip = str(payload.get("tv_ip") or "").strip()
    tv_type = str(payload.get("tv_type") or AndroidTVTelevision.adapter_id)

    adapter_class = _mobile_tv_adapters().get(tv_type)

    if adapter_class is None:
        return _tv_pairing_error_response(
            TelevisionConfigurationError(
                "That television type isn't supported yet."
            ),
            status_code=400,
            error_code="unsupported_tv_type",
        )

    if _mobile_tv_pairing_adapter is not None:
        _mobile_tv_pairing_adapter.cancel_pairing()
        _mobile_tv_pairing_adapter = None

    # LG/Samsung have no typed code - pair() is one blocking call (up
    # to their own pairing_timeout) that waits for the user to press
    # Allow on the TV's own remote, so there is no second /complete
    # step for them: a success here is already a finished pairing.
    if not getattr(adapter_class, "PAIRING_REQUIRES_CODE", False):
        try:
            adapter = adapter_class(tv_ip)
            credentials = adapter.pair()
        except TelevisionConfigurationError as error:
            return _tv_pairing_error_response(
                error, status_code=400, error_code="invalid_address"
            )
        except TelevisionPairingError as error:
            return _tv_pairing_error_response(error)

        try:
            _save_paired_television(adapter, credentials)
        except (SecureSettingsError, SetupProfileError) as error:
            return _tv_pairing_error_response(error, status_code=500)

        response = jsonify(
            {
                "requires_code": False,
                "paired": True,
                "tv_ip": adapter.host,
            }
        )
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    try:
        adapter = adapter_class(tv_ip)
        name, _mac = adapter.start_pairing()
    except TelevisionConfigurationError as error:
        return _tv_pairing_error_response(
            error, status_code=400, error_code="invalid_address"
        )
    except TelevisionPairingError as error:
        return _tv_pairing_error_response(error)

    _mobile_tv_pairing_adapter = adapter

    response = jsonify(
        {"requires_code": True, "tv_name": name or "the television"}
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.post("/api/mobile/tv-pairing/complete")
def mobile_api_tv_pairing_complete_route():

    _require_mobile_api_token()

    global _mobile_tv_pairing_adapter

    if _mobile_tv_pairing_adapter is None:
        return _tv_pairing_error_response(
            TelevisionPairingError(
                "Start pairing again before entering the code."
            ),
            status_code=409,
        )

    adapter = _mobile_tv_pairing_adapter
    _mobile_tv_pairing_adapter = None

    payload = request.get_json(silent=True) or {}
    pin = str(payload.get("pin") or "").strip()

    try:
        credentials = adapter.finish_pairing(pin)
    except TelevisionPairingError as error:
        return _tv_pairing_error_response(error)

    try:
        _save_paired_television(adapter, credentials)
    except (SecureSettingsError, SetupProfileError) as error:
        return _tv_pairing_error_response(error, status_code=500)

    response = jsonify({"paired": True, "tv_ip": adapter.host})
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@home.get("/players/nuvio/bridge/<path:subpath>")
def nuvio_bridge_route(subpath):

    # Every request through this bridge is sent upstream carrying the
    # user's own AIOStreams login (uuid + encrypted password), so the
    # answers are streams backed by their own debrid account. Nuvio
    # Desktop runs on this same PC and always reaches it at 127.0.0.1
    # (see NuvioAIOStreamsBridge.manifest_url), so - like the tray
    # routes - it is never offered to other devices, even when
    # network access for Setup has been switched on.
    _require_loopback_request()

    try:
        result = nuvio_bridge.fetch(
            subpath,
            request.query_string.decode(
                "latin-1"
            ),
        )
    except TemplateUpdateError as error:
        response = make_response(
            {
                "error": "Nuvio bridge unavailable",
                "message": str(error),
            },
            503,
        )
    else:
        # Always JSON, whatever AIOStreams itself labelled it: this
        # bridge only ever carries Stremio addon JSON, and passing an
        # upstream type through could let other content render as a
        # page on StreamGaffer's own local origin.
        response = Response(
            result.body,
            status=result.status_code,
            content_type="application/json",
        )

    response.headers["Cache-Control"] = (
        "no-store, max-age=0"
    )
    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )

    return response


@home.post("/services/<requested_slug>/control/<action>")
def service_control_route(requested_slug, action):

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_control_token,
    ):

        abort(403)

    if action not in service_controller.ALLOWED_ACTIONS:

        abort(404)

    configured_service = next(
        (
            service
            for service in service_status.services
            if service_slug(
                getattr(service, "name", "")
            )
            == service_slug(requested_slug)
        ),
        None,
    )

    if configured_service is None:

        abort(404)

    result = service_controller.control(
        action,
        getattr(
            configured_service,
            "container",
            None,
        ),
    )

    return redirect(
        url_for(
            "home.service_view_route",
            service_slug=requested_slug,
            service_status=(
                "updated"
                if result["ok"]
                else "failed"
            ),
            service_message=result["message"],
        )
    )


@history.get("/history")
def history_route():

    requested_limit = request.args.get(
        "limit",
        "15",
    )

    try:

        limit = int(requested_limit)

    except ValueError:

        return {
            "error": (
                "limit must be a whole number"
            )
        }, 400

    limit = max(
        1,
        min(limit, 15),
    )

    sessions = history_store.read(
        limit=limit
    )

    return {
        "count": len(sessions),
        "sessions": sessions,
    }


def _display_device_name(name):

    # Windows prefixes a device index ("2 - ") when two devices share a
    # name. It is meaningless to the user, so it is not shown.
    return re.sub(r"^\s*\d{1,2}\s+-\s+", "", str(name or "")).strip()


def _playback_history_summary(sessions):

    attention_count = sum(
        1
        for session in sessions
        if _history_session_needs_attention(
            session
        )
    )

    if not sessions:

        history_summary = {
            "session_count": 0,
            "status": "empty",
            "status_label": "No sessions yet",
            "status_detail": (
                "There is no restoration status "
                "to review."
            ),
        }

    elif attention_count:

        noun = (
            "session"
            if attention_count == 1
            else "sessions"
        )

        history_summary = {
            "session_count": len(sessions),
            "status": "attention",
            "status_label": (
                f"{attention_count} {noun} need"
                f"{'s' if attention_count == 1 else ''} review"
            ),
            "status_detail": (
                "Restoration was not confirmed."
            ),
        }

    else:

        history_summary = {
            "session_count": len(sessions),
            "status": "clear",
            "status_label": "All clear",
            "status_detail": (
                "Every session restored or "
                "continued safely."
            ),
        }

    return history_summary


def _history_session_needs_attention(session):

    if session.get("continued_to_next") is True:

        return False

    if session.get("display_restored") is not True:

        return True

    return any(
        session.get(key) is False
        for key in (
            "audio_restored",
            "receiver_restored",
        )
    )


@history.get("/history/view")
def history_view_route():

    sessions = history_store.read(
        limit=15
    )

    history_summary = (
        _playback_history_summary(
            sessions
        )
    )

    history_result = None

    result_status = request.args.get(
        "history_status"
    )

    result_message = request.args.get(
        "history_message"
    )

    if result_status and result_message:

        history_result = {
            "status": result_status,
            "message": result_message,
        }

    for session in sessions:

        session["output_signal"] = (
            OutputSignalReadModel.from_session(session)
        )

        audio_output = session.get("audio_output")

        if isinstance(audio_output, dict) and audio_output.get("name"):

            audio_output["display_name"] = _display_device_name(
                audio_output["name"]
            )

        playback_data = session.get(
            "playback"
        )

        if not isinstance(
            playback_data,
            dict,
        ):

            continue

        if not playback_data.get("title"):

            playback_data["title"] = (
                friendly_media_title(
                    playback_data.get(
                        "filename"
                    )
                )
            )

    browser_token = request.cookies.get(
        history_token_cookie
    )

    if not _history_token_is_signed(browser_token):
        browser_token = _new_signed_history_token()

    response = make_response(
        render_template(
            "playback_history.html",
            sessions=sessions,
            history_summary=history_summary,
            history_management_token=browser_token,
            history_result=history_result,
        )
    )
    response.headers["Cache-Control"] = (
        "no-store, max-age=0"
    )
    response.set_cookie(
        history_token_cookie,
        browser_token,
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        samesite="Strict",
        path="/history",
    )

    return response


def _history_signing_key():

    # Kept in the private settings store rather than made up afresh
    # each run, so a delete form that was already open when
    # StreamGaffer restarted still works afterwards. If the store
    # cannot be used, fall back to this run's own random token (forms
    # opened before a restart then simply need a page refresh).
    try:
        key = secure_settings_store.get(
            SecureSettingsStore.HISTORY_FORM_SECRET
        )

        if not key:
            key = secrets.token_urlsafe(32)
            secure_settings_store.set(
                SecureSettingsStore.HISTORY_FORM_SECRET,
                key,
            )

        return key
    except (SecureSettingsError, OSError):
        return history_management_token


def _history_token_signature(nonce):

    return hmac.new(
        _history_signing_key().encode("utf-8"),
        nonce.encode("utf-8"),
        "sha256",
    ).hexdigest()


def _new_signed_history_token():

    # The delete forms use a double-submit cookie: the same value in
    # the cookie and in the form. Cookies are shared between every
    # port on localhost, so another local web page (a Docker service's
    # own page, say) could plant its own cookie and form value that
    # match each other. Signing the value with a private secret means
    # only a token StreamGaffer itself issued is accepted.
    nonce = secrets.token_urlsafe(24)

    return nonce + "." + _history_token_signature(nonce)


def _history_token_is_signed(token):

    if not token or len(token) > 200 or "." not in token:
        return False

    nonce, _, signature = token.partition(".")

    return bool(nonce) and tokens_match(
        signature,
        _history_token_signature(nonce),
    )


def _valid_history_token():

    submitted_token = request.form.get(
        "token",
        "",
    )
    browser_token = request.cookies.get(
        history_token_cookie,
        "",
    )

    return bool(
        submitted_token
        and browser_token
        and len(submitted_token) <= 200
        and len(browser_token) <= 200
        and _history_token_is_signed(browser_token)
        and tokens_match(
            submitted_token,
            browser_token,
        )
    )


@history.post("/history/<session_id>/delete")
def history_delete_route(session_id):

    if not _valid_history_token():

        abort(403)

    deleted = history_store.delete(session_id)

    if deleted is True:

        result_status = "updated"
        message = "The playback history entry was deleted."

    elif deleted is False:

        result_status = "current"
        message = "That playback history entry no longer exists."

    else:

        result_status = "failed"
        message = "StreamGaffer could not delete that history entry."

    return redirect(
        url_for(
            "history.history_view_route",
            history_status=result_status,
            history_message=message,
        )
    )


@history.post("/history/delete-all")
def history_delete_all_route():

    if not _valid_history_token():

        abort(403)

    deleted_count = history_store.clear()

    if deleted_count is None:

        result_status = "failed"
        message = "StreamGaffer could not clear playback history."

    elif deleted_count == 0:

        result_status = "current"
        message = "Playback history is already empty."

    else:

        result_status = "updated"
        message = (
            f"Deleted {deleted_count} playback "
            "history entries."
        )

    return redirect(
        url_for(
            "history.history_view_route",
            history_status=result_status,
            history_message=message,
        )
    )


@home.post("/services/discovered/<candidate_id>/add")
def discovered_service_add_route(candidate_id):

    submitted_token = request.form.get(
        "token",
        "",
    )

    if not tokens_match(
        submitted_token,
        service_registration_token,
    ):

        abort(403)

    candidate = service_discovery.get_candidate(
        candidate_id,
        configured_services=service_status.services,
    )

    if candidate is None:

        return redirect(
            url_for(
                "home.operations_route",
                update_status="current",
                update_message=(
                    "That Docker service is no longer "
                    "available to add."
                ),
            )
        )

    result = service_registry.add(
        candidate,
        display_name=request.form.get("name"),
    )

    if result["status"] == "added":

        service_status.reload()

    result_status = result["status"]

    if result_status == "added":

        result_status = "updated"

    elif result_status == "exists":

        result_status = "current"

    return redirect(
        url_for(
            "home.operations_route",
            update_status=result_status,
            update_message=result["message"],
        )
    )
