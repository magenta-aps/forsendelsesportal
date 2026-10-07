import os

REDIS = {
    "HOST": os.environ.get("REDIS_HOST", "redis"),
    "PORT": 6379,
    "DB": 1,
    "DEFAULT_TIMEOUT": 360,
}

RQ_QUEUES = {"default": REDIS, "high": REDIS, "low": REDIS}
REDIS_CLEANUP_SECONDS = os.environ.get("REDIS_CLEANUP_SECONDS", 2 * 24 * 60 * 60)
