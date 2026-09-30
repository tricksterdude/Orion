import time
import requests

from app.network_address import is_local_network_url


class HealthManager:

    def check(self, url):

        # Every device integration (LG, Samsung, Roku, Vizio, PJLink,
        # Android TV, and all seven receiver brands) already refuses to
        # store or connect to anything outside the local network - this
        # was the one place that would request whatever URL it was
        # given. Every current caller already only ever passes a
        # Setup-validated provider address or an auto-discovered local
        # Docker URL, so this is defense in depth against a future
        # caller introducing one that isn't, not a fix for a live
        # exploit path today. Reuses the same is_local_network_url()
        # check a stored player key/password is already gated behind
        # before being sent, rather than a new pattern.
        if not is_local_network_url(url):

            return {
                "healthy": False,
                "status_code": None,
                "response_time": None,
            }

        try:

            start = time.perf_counter()

            response = requests.get(
                url,
                timeout=3
            )

            elapsed = (
                time.perf_counter() - start
            ) * 1000

            # A 401 means the service answered and is genuinely up -
            # it is only refusing an unauthenticated request, the same
            # way Plex's own web root does for anything but /identity
            # (see ServiceStatus._health_url). A container that isn't
            # actually running can't produce a 401 at all, so treating
            # it as "responding" here can never hide a real outage.
            healthy = (
                response.status_code < 400
                or response.status_code == 401
            )

            return {
                "healthy": healthy,
                "status_code": response.status_code,
                "response_time": round(elapsed, 1)
            }

        except requests.RequestException:

            return {
                "healthy": False,
                "status_code": None,
                "response_time": None
            }