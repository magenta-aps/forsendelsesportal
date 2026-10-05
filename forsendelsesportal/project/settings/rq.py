import os

REDIS = {
    "HOST": os.environ.get("REDIS_HOST", "redis"),
    "PORT": 6379,
    "DB": 1,
    "DEFAULT_TIMEOUT": 360,
}

RQ_QUEUES = {"default": REDIS, "high": REDIS, "low": REDIS}
