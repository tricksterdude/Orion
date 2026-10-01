# Stop grace defaults and bounds shared by Setup and the runtime.
EPISODE_DEFAULT = 30
MOVIE_DEFAULT = 10
UNKNOWN_DEFAULT = 8

EPISODE_MAX = 180
MOVIE_MAX = 60
UNKNOWN_MAX = 180

STOP_GRACE_FIELDS = {
    "episode_stop_grace_seconds": ("Episode wait", EPISODE_DEFAULT, EPISODE_MAX),
    "movie_stop_grace_seconds": ("Movie wait", MOVIE_DEFAULT, MOVIE_MAX),
    "unknown_stop_grace_seconds": ("Unknown-type wait", UNKNOWN_DEFAULT, UNKNOWN_MAX),
}
