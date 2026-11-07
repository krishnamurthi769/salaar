"""Gunicorn configuration.

Two things here are not the defaults, and both matter:

  * **`timeout` is generous.** A chat response streams for as long as the model
    takes; the default 30s would kill a legitimate answer mid-sentence.
  * **threads, not processes, for I/O.** The workload is waiting on providers and
    the database, so a small number of threaded workers goes further than many
    single-threaded ones — and keeps memory predictable.
"""
import multiprocessing
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("GUNICORN_WORKERS", min(4, multiprocessing.cpu_count() * 2 + 1)))
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", 4))

# Long enough for a slow provider, short enough that a wedged worker is recycled.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", 180))
graceful_timeout = 30
keepalive = 5

# Recycle workers periodically so a slow leak cannot accumulate.
max_requests = 1000
max_requests_jitter = 100

# Streaming responses must not be buffered by the worker.
sendfile = False

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(L)s %(p)s'

# Only trust forwarded headers from the proxy in front of us.
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1")
