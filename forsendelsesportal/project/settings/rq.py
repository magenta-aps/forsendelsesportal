import os

REDIS = {
    "HOST": os.environ.get("REDIS_HOST", "redis"),
    "PORT": 6379,
    "DB": 1,
    "DEFAULT_TIMEOUT": 360,
}

RQ_QUEUES = {
    "fetch": REDIS,
    "odt": REDIS,
    "pdf": REDIS,
    "monitor": REDIS,
    "eboks": REDIS,
}
REDIS_CLEANUP_SECONDS = os.environ.get("REDIS_CLEANUP_SECONDS", 2 * 24 * 60 * 60)
