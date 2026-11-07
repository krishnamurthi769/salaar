"""Source adapters. One per shape of upstream, registered by kind."""
from apps.knowledge.adapters.files import FileDropAdapter
from apps.knowledge.adapters.jsonapi import JsonApiAdapter
from apps.knowledge.adapters.rss import RSSAdapter

ADAPTERS = {
    "rss": RSSAdapter,
    "json_api": JsonApiAdapter,
    "file_drop": FileDropAdapter,
}

__all__ = ("ADAPTERS", "FileDropAdapter", "JsonApiAdapter", "RSSAdapter")
