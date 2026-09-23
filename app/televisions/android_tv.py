import asyncio
import ipaddress
import json
import os
import queue
import re
import tempfile
import threading
import time

from androidtvremote2 import (
    AndroidTVRemote,
    CannotConnect,
    ConnectionClosed,
    InvalidAuth,
)
from androidtvremote2.certificate_generator import generate_selfsigned_cert

from app.secure_settings import SecureSettingsStore
from app.televisions.base import (
    TelevisionAdapter,
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.models import (
    TelevisionCapabilities,
    TelevisionStatus,
)


class AndroidTVTelevision(TelevisionAdapter):

    adapter_id = "android_tv"
    adapter_name = "Android TV / Google TV"
    SECURE_SETTINGS_KEY = SecureSettingsStore.ANDROID_TV_CLIENT_CREDENTIALS
    PAIRING_REQUIRES_CODE = True
    CLIENT_NAME = "StreamGaffer"
    CAPABILITIES = TelevisionCapabilities(
        power_state=True,
        foreground_app=True,
        control=False,
    )

    # Unlike LG's plain socket status check, every real status() call here
    # opens and tears down a fresh mutual-TLS connection to the TV - live
    # confirmed (23 September 2026) to visibly disrupt audio/video sync on
    # a real TCL Android TV set when CinemaStateMonitor's normal 5-second
    # poll ran that handshake nonstop for the whole length of a film. A
    # short cache keeps that background monitoring loop from re-connecting
    # on every tick without needing to change its generic, shared polling
    # logic (which the cheaper LG/receiver/display checks still rely on
    # running every 5 seconds). Class-level, not instance-level, because
    # TelevisionManager.configured() builds a fresh adapter instance on
    # every call.
    STATUS_CACHE_SECONDS = 20.0
    _status_cache = {}
    _status_cache_lock = threading.Lock()
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )

    def __init__(
        self,
        host,
        timeout=5.0,
        pairing_timeout=90.0,
    ):
        self.host = self.validate_host(host)
        self.timeout = float(timeout)
        self.pairing_timeout = float(pairing_timeout)
        self._pairing_code_queue = None
        self._pairing_result = None
        self._pairing_thread = None

    @classmethod
    def validate_host(cls, value):
        host = str(value or "").strip()

        if not host or any(character in host for character in "/\\?#@"):
            raise TelevisionConfigurationError(
                "Enter only the television's local IP address or host name."
            )

        try:
            address = ipaddress.ip_address(host)
            if not (
                address.is_private
                or address.is_loopback
                or address.is_link_local
            ):
                raise TelevisionConfigurationError(
                    "The television must use a local network address."
                )
            return host
        except ValueError:
            pass

        if not cls.HOST_PATTERN.fullmatch(host):
            raise TelevisionConfigurationError(
                "The television address is invalid."
            )

        local_name = (
            "." not in host
            or host.casefold().endswith(
                (".local", ".lan", ".home", ".home.arpa", ".internal")
            )
        )
        if not local_name:
            raise TelevisionConfigurationError(
                "The television must use a local network host name."
            )
        return host

    @staticmethod
    def _text(value):
        text = " ".join(str(value or "").split())
        return text[:120] or None

    @staticmethod
    def _write_temp_credentials(cert_pem, key_pem):
        cert_fd, cert_path = tempfile.mkstemp(
            prefix="orion_atv_cert_", suffix=".pem"
        )
        key_fd, key_path = tempfile.mkstemp(
            prefix="orion_atv_key_", suffix=".pem"
        )
        try:
            with os.fdopen(cert_fd, "wb") as handle:
                handle.write(cert_pem)
            with os.fdopen(key_fd, "wb") as handle:
                handle.write(key_pem)
        except Exception:
            for path in (cert_path, key_path):
                try:
                    os.remove(path)
                except OSError:
                    pass
            raise
        return cert_path, key_path

    @staticmethod
    def _remove_temp_credentials(cert_path, key_path):
        for path in (cert_path, key_path):
            try:
                os.remove(path)
            except OSError:
                pass

    def pair(self):
        raise TelevisionPairingError(
            "Android TV pairing needs a code read from the television "
            "screen - start pairing, then submit the code."
        )

    def start_pairing(self):
        if self._pairing_thread is not None:
            raise TelevisionPairingError(
                "A pairing attempt is already in progress."
            )

        self._pairing_code_queue = queue.Queue(maxsize=1)
        self._pairing_result = queue.Queue(maxsize=1)
        ready = threading.Event()
        ready_info = {}

        def run():
            try:
                asyncio.run(self._async_pair(ready, ready_info))
            except Exception as error:
                if not ready.is_set():
                    ready_info["error"] = error
                    ready.set()
                try:
                    self._pairing_result.put_nowait(("error", error))
                except queue.Full:
                    pass

        self._pairing_thread = threading.Thread(target=run, daemon=True)
        self._pairing_thread.start()

        if not ready.wait(timeout=self.timeout + 5.0):
            self._reset_pairing()
            raise TelevisionPairingError(
                "The Android TV did not start pairing in time."
            )

        if "error" in ready_info:
            self._reset_pairing()
            raise TelevisionPairingError(
                "Could not reach the Android TV to start pairing."
            ) from ready_info["error"]

        return ready_info.get("name"), ready_info.get("mac")

    async def _async_pair(self, ready, ready_info):
        cert_pem, key_pem = generate_selfsigned_cert(self.CLIENT_NAME)
        certfile, keyfile = self._write_temp_credentials(cert_pem, key_pem)
        try:
            remote = AndroidTVRemote(
                self.CLIENT_NAME, certfile, keyfile, self.host
            )
            name, mac = await asyncio.wait_for(
                remote.async_get_name_and_mac(), timeout=self.timeout
            )
            ready_info["name"] = name
            ready_info["mac"] = mac
            await asyncio.wait_for(
                remote.async_start_pairing(), timeout=self.timeout
            )
            # Only after pairing has actually started (the TV is now
            # showing a code) does start_pairing() get to return - a
            # failure above must reach ready_info as an error instead,
            # see the except clause below.
            ready.set()

            loop = asyncio.get_running_loop()
            try:
                code = await loop.run_in_executor(
                    None,
                    lambda: self._pairing_code_queue.get(
                        timeout=self.pairing_timeout
                    ),
                )
            except queue.Empty:
                remote.disconnect()
                self._pairing_result.put(("timeout", None))
                return

            if code is None:
                remote.disconnect()
                self._pairing_result.put(("cancelled", None))
                return

            try:
                await remote.async_finish_pairing(code)
            except InvalidAuth as error:
                self._pairing_result.put(("invalid", error))
                return
            except ConnectionClosed as error:
                self._pairing_result.put(("error", error))
                return

            credentials = json.dumps(
                {
                    "cert": cert_pem.decode("utf-8"),
                    "key": key_pem.decode("utf-8"),
                }
            )
            self._pairing_result.put(("ok", credentials))
        except (CannotConnect, ConnectionClosed, asyncio.TimeoutError) as error:
            if not ready.is_set():
                ready_info["error"] = error
                ready.set()
            else:
                self._pairing_result.put(("error", error))
        finally:
            self._remove_temp_credentials(certfile, keyfile)

    def finish_pairing(self, code):
        if self._pairing_code_queue is None:
            raise TelevisionPairingError(
                "Start pairing again before entering the code."
            )

        try:
            self._pairing_code_queue.put_nowait(str(code or "").strip())
        except queue.Full:
            pass

        try:
            outcome, payload = self._pairing_result.get(
                timeout=self.pairing_timeout
            )
        except queue.Empty:
            self._reset_pairing()
            raise TelevisionPairingError(
                "The Android TV did not respond to the pairing code in time."
            )

        self._reset_pairing()

        if outcome == "ok":
            return payload
        if outcome == "invalid":
            raise TelevisionPairingError(
                "That pairing code was not accepted."
            )
        if outcome == "timeout":
            raise TelevisionPairingError(
                "Pairing timed out waiting for a code."
            )
        raise TelevisionPairingError(
            "The Android TV pairing request did not complete."
        )

    def cancel_pairing(self):
        if self._pairing_code_queue is not None:
            try:
                self._pairing_code_queue.put_nowait(None)
            except queue.Full:
                pass
        self._reset_pairing()

    def _reset_pairing(self):
        self._pairing_thread = None
        self._pairing_code_queue = None
        self._pairing_result = None

    def _cached_status(self, client_key):
        with self._status_cache_lock:
            entry = self._status_cache.get((self.host, client_key))

        if entry is None:
            return None

        status, fetched_monotonic = entry

        if time.monotonic() - fetched_monotonic > self.STATUS_CACHE_SECONDS:
            return None

        return status

    def _store_cached_status(self, client_key, status):
        with self._status_cache_lock:
            self._status_cache[(self.host, client_key)] = (
                status,
                time.monotonic(),
            )

    def status(self, client_key):
        if not str(client_key or "").strip():
            raise TelevisionUnavailableError(
                "Pair the Android TV from Setup before monitoring it."
            )

        cached = self._cached_status(client_key)
        if cached is not None:
            return cached

        try:
            credentials = json.loads(client_key)
            cert_pem = credentials["cert"].encode("utf-8")
            key_pem = credentials["key"].encode("utf-8")
        except (ValueError, KeyError, AttributeError, TypeError) as error:
            raise TelevisionUnavailableError(
                "The Android TV pairing key is unreadable. Pair again "
                "from Setup."
            ) from error

        certfile, keyfile = self._write_temp_credentials(cert_pem, key_pem)
        try:
            status = asyncio.run(self._async_status(certfile, keyfile))
        except TelevisionUnavailableError:
            raise
        except Exception as error:
            raise TelevisionUnavailableError(
                "The Android TV did not complete StreamGaffer's "
                "read-only status check."
            ) from error
        finally:
            self._remove_temp_credentials(certfile, keyfile)

        # Only a genuinely successful read is cached - a failure retries
        # at full speed next time rather than repeating a stale error.
        self._store_cached_status(client_key, status)
        return status

    async def _async_status(self, certfile, keyfile):
        remote = AndroidTVRemote(
            self.CLIENT_NAME, certfile, keyfile, self.host
        )
        try:
            await asyncio.wait_for(
                remote.async_connect(), timeout=self.timeout
            )
        except InvalidAuth as error:
            raise TelevisionUnavailableError(
                "Pair the Android TV again from Setup - StreamGaffer's "
                "key was not accepted."
            ) from error
        except (CannotConnect, ConnectionClosed, asyncio.TimeoutError) as error:
            raise TelevisionUnavailableError(
                "The Android TV did not answer StreamGaffer's read-only "
                "connection."
            ) from error

        device_info = remote.device_info or {}
        status = TelevisionStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            available=True,
            capabilities=self.CAPABILITIES,
            model=self._text(device_info.get("model")),
            power=self._text("on" if remote.is_on else "off"),
            foreground_app=self._text(remote.current_app) or None,
            picture_mode=None,
            output_verified=False,
        )
        remote.disconnect()
        return status
