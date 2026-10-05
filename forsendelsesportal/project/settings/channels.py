import os

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [
                {
                    "address": f"redis://{os.environ.get('REDIS_HOST', 'redis')}:6379",
                    "socket_timeout": None,
                }
            ],
            "expiry": 300,
        },
    },
}
