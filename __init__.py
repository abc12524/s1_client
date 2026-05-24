"""S1 Forum API Client."""

from .client import S1Client, S1Error, Forum, ForumCategory, Thread, Post, ThreadType, PageInfo

__all__ = [
    "S1Client",
    "S1Error",
    "Forum",
    "ForumCategory",
    "Thread",
    "Post",
    "ThreadType",
    "PageInfo",
]
