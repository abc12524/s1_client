"""
S1 Forum API Client
====================
Python client for the S1 (stage1st.com) Discuz! forum API.
Uses the web/mobile API.
"""

from __future__ import annotations

import json
import os
import re
import time
import warnings
from dataclasses import dataclass, field
from typing import Any, Optional

import requests
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning, module="bs4")

DEFAULT_HOST = "stage1st.com"
THREADS_PER_PAGE = 50
POSTS_PER_PAGE = 40
REQUEST_INTERVAL = 2.0  # minimum seconds between API requests
COOKIE_FILE = os.path.join(os.path.expanduser("~"), ".s1_cookies.json")


class S1Error(Exception):
    """Raised when the API returns an error or login fails."""


@dataclass
class Forum:
    fid: str
    name: str
    threads: int
    today_posts: int


@dataclass
class ForumCategory:
    name: str
    forums: list[Forum]


@dataclass
class ThreadType:
    type_id: str
    type_name: str


@dataclass
class Thread:
    tid: str
    title: str
    author: str
    author_id: int
    replies: int
    fid: str
    type_name: Optional[str] = None
    is_hide: bool = False
    display_order: int = 0


@dataclass
class Rating:
    score: int
    user: str
    time: str
    reason: str


@dataclass
class Post:
    pid: int
    author: str
    author_id: str
    message: str
    number: str
    is_first: bool
    datetime: int
    is_op: bool = False
    rates: list[Rating] = field(default_factory=list)


@dataclass
class PageInfo:
    page: int
    total: int
    has_next: bool


class S1Client:
    """Client for the S1 Discuz! forum API.

    Uses the web/mobile API with cookie-based session management.
    Rate-limited to avoid triggering anti-spam measures.
    Login is optional for read-only operations (forums, threads, posts).
    """

    def __init__(self, host: str = DEFAULT_HOST) -> None:
        self.base_url = f"https://{host}/2b"
        self.api_url = f"{self.base_url}/api/mobile"

        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Linux; Android 14) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.6099.230 Mobile Safari/537.36 "
                    "S1Next/200"
                ),
                "Accept": "application/json, text/plain, */*",
            }
        )
        self._uid: Optional[str] = None
        self._username: Optional[str] = None
        self._formhash: Optional[str] = None
        self._logged_in = False
        self._last_request = 0.0
        self._load_cookies()

    def _load_cookies(self) -> None:
        """Load saved cookies from disk."""
        if os.path.exists(COOKIE_FILE):
            try:
                with open(COOKIE_FILE) as f:
                    cookies = json.load(f)
                for k, v in cookies.items():
                    self.session.cookies[k] = v
            except (json.JSONDecodeError, OSError):
                pass

    def _save_cookies(self) -> None:
        """Save current session cookies to disk."""
        try:
            with open(COOKIE_FILE, "w") as f:
                json.dump(dict(self.session.cookies), f)
        except OSError:
            pass

    def _rate_limit(self) -> None:
        """Ensure minimum interval between API requests."""
        elapsed = time.time() - self._last_request
        if elapsed < REQUEST_INTERVAL:
            time.sleep(REQUEST_INTERVAL - elapsed)
        self._last_request = time.time()

    # ── Auth ──────────────────────────────────────────────────────────

    @property
    def is_logged_in(self) -> bool:
        return self._logged_in

    @property
    def uid(self) -> Optional[str]:
        return self._uid

    @property
    def username(self) -> Optional[str]:
        return self._username

    @property
    def formhash(self) -> Optional[str]:
        return self._formhash

    def login(self, username: str, password: str) -> dict[str, Any]:
        """Log in via the Discuz! mobile API.

        Sets session cookies and populates uid / username / formhash.
        Returns the raw API response data dict.
        """
        self._rate_limit()
        url = f"{self.api_url}/index.php?module=login&loginsubmit=yes&loginfield=auto&cookietime=2592000"
        data = {"username": username, "password": password}

        resp = self.session.post(url, data=data)
        resp.raise_for_status()
        body = _parse_json(resp.text)

        # Check for error
        error = body.get("error")
        if error:
            raise S1Error(f"Login failed: {error}")

        # Extract account info from Variables
        variables = body.get("Variables", {})
        self._uid = variables.get("member_uid")
        self._username = variables.get("member_username")
        self._formhash = variables.get("formhash")

        if not self._uid:
            msg = body.get("Message", {}).get("messagestr", "unknown error")
            raise S1Error(f"Login failed: {msg}")

        self._logged_in = True

        # Save session cookies for persistence
        self._save_cookies()

        # Refresh authenticity token
        self._refresh_formhash()

        return body

    def _refresh_formhash(self) -> None:
        """Refresh the formhash (authenticity token)."""
        try:
            self._rate_limit()
            resp = self.session.get(f"{self.api_url}/index.php?module=toplist")
            resp.raise_for_status()
            body = _parse_json(resp.text)
            variables = body.get("Variables", {})
            if variables.get("formhash"):
                self._formhash = variables["formhash"]
        except Exception:
            pass  # non-critical, keep existing formhash

    # ── Forum index ───────────────────────────────────────────────────

    def get_forum_groups(self) -> list[ForumCategory]:
        """Fetch all forum categories and their forums.

        Returns a list of ForumCategory, each containing a list of Forums.
        """
        self._rate_limit()
        resp = self.session.get(f"{self.api_url}/index.php?module=forumindex")
        resp.raise_for_status()
        body = _parse_json(resp.text)

        variables = body.get("Variables", {})
        cat_list = variables.get("catlist", []) or []
        forum_list_raw = variables.get("forumlist", []) or []

        # Build a lookup from fid -> Forum
        forums_by_id: dict[str, Forum] = {}
        for f in forum_list_raw:
            forums_by_id[f["fid"]] = Forum(
                fid=f["fid"],
                name=f.get("name", ""),
                threads=int(f.get("threads", 0)),
                today_posts=int(f.get("todayposts", 0)),
            )

        categories: list[ForumCategory] = []
        for cat in cat_list:
            cat_name = cat.get("name", "")
            forum_ids = cat.get("forums", []) or []
            cat_forums: list[Forum] = []
            for fid in forum_ids:
                forum = forums_by_id.get(str(fid))
                if forum is not None:
                    cat_forums.append(forum)
            categories.append(ForumCategory(name=cat_name, forums=cat_forums))

        return categories

    # ── Thread list ───────────────────────────────────────────────────

    def get_threads(
        self,
        fid: str,
        page: int = 1,
        type_id: Optional[str] = None,
    ) -> tuple[list[Thread], PageInfo, list[ThreadType]]:
        """Fetch threads in a forum.

        Returns (threads, page_info, thread_types).
        """
        params: dict[str, str] = {
            "module": "forumdisplay",
            "version": "4",
            "filter": "typeid",
            "tpp": str(THREADS_PER_PAGE),
            "fid": fid,
            "page": str(page),
        }
        if type_id:
            params["typeid"] = type_id

        self._rate_limit()
        resp = self.session.get(f"{self.api_url}/index.php", params=params)
        resp.raise_for_status()
        body = _parse_json(resp.text)

        variables = body.get("Variables", {})
        raw_threads = variables.get("forum_threadlist", []) or []

        # Parse thread types
        thread_types: list[ThreadType] = []
        types_node = variables.get("threadtypes", {}) or {}
        raw_types = types_node.get("types") if isinstance(types_node, dict) else None
        if isinstance(raw_types, dict):
            for tid, tname in raw_types.items():
                thread_types.append(ThreadType(type_id=tid, type_name=str(tname)))

        # Build type_id -> type_name map
        type_map = {t.type_id: t.type_name for t in thread_types}

        # Parse forum info for pagination
        forum_info = variables.get("forum", {}) or {}
        if isinstance(forum_info, dict):
            total_threads = int(forum_info.get("threads", 0))
        else:
            total_threads = 0

        threads: list[Thread] = []
        for t in raw_threads:
            type_name = type_map.get(t.get("typeid", ""))
            threads.append(
                Thread(
                    tid=str(t["tid"]),
                    title=t.get("subject", ""),
                    author=t.get("author", ""),
                    author_id=int(t.get("authorId", 0)),
                    replies=int(t.get("replies", 0)),
                    fid=t.get("fid", fid),
                    type_name=type_name,
                    is_hide=t.get("_isHide", False),
                    display_order=int(t.get("displayorder", 0)),
                )
            )

        total_pages = max(1, (total_threads + THREADS_PER_PAGE - 1) // THREADS_PER_PAGE)
        page_info = PageInfo(
            page=page,
            total=total_pages,
            has_next=page < total_pages,
        )

        return threads, page_info, thread_types

    # ── Posts / replies ───────────────────────────────────────────────

    def get_posts(
        self,
        tid: str,
        page: int = 1,
        author_id: Optional[str] = None,
    ) -> tuple[list[Post], PageInfo, Optional[Thread]]:
        """Fetch posts (replies) in a thread.

        Returns (posts, page_info, thread_info).
        """
        params: dict[str, str] = {
            "module": "viewthread",
            "version": "4",
            "ppp": str(POSTS_PER_PAGE),
            "tid": tid,
            "page": str(page),
        }
        if author_id:
            params["authorid"] = author_id

        self._rate_limit()
        resp = self.session.get(f"{self.api_url}/index.php", params=params)
        resp.raise_for_status()
        body = _parse_json(resp.text)

        variables = body.get("Variables", {})
        raw_posts = variables.get("postlist", []) or []

        # Parse thread overview
        thread_info_raw = variables.get("thread")
        thread_info: Optional[Thread] = None
        if isinstance(thread_info_raw, dict):
            thread_info = Thread(
                tid=str(thread_info_raw.get("tid", tid)),
                title=thread_info_raw.get("subject", ""),
                author=thread_info_raw.get("author", ""),
                author_id=int(thread_info_raw.get("authorId", 0)),
                replies=int(thread_info_raw.get("replies", 0)),
                fid=thread_info_raw.get("fid", ""),
            )

        # Identify OP author for is_op marking
        op_author = thread_info.author if thread_info else None

        posts: list[Post] = []
        for p in raw_posts:
            # message comes from @JsonCreator mapping "first" and "message"
            message = p.get("message") or ""
            if not message and "_reply" in p:
                message = p["_reply"]

            post = Post(
                pid=int(p.get("pid", 0)),
                author=p.get("author", ""),
                author_id=str(p.get("authorid", "")),
                message=message,
                number=str(p.get("number", "")),
                is_first=p.get("first") == "1",
                datetime=int(p.get("dbdateline", 0)),
                is_op=p.get("author") == op_author if op_author else False,
            )
            posts.append(post)

        # Pagination: try to infer from total count in response
        total_posts = 0
        if thread_info:
            total_posts = thread_info.replies + 1  # +1 for the first post
        total_pages = max(1, (total_posts + POSTS_PER_PAGE - 1) // POSTS_PER_PAGE)
        page_info = PageInfo(
            page=page,
            total=total_pages,
            has_next=page < total_pages,
        )

        return posts, page_info, thread_info

    def get_rates(self, tid: str, pid: str) -> list[Rating]:
        """获取帖子的评分记录（评分、用户、时间、理由）。"""
        self._rate_limit()
        resp = self.session.get(
            f"{self.base_url}/forum.php",
            params={
                "mod": "misc", "action": "viewratings",
                "inajax": "1", "tid": tid, "pid": pid,
            },
        )
        # 提取 CDATA 中的 HTML
        import re
        m = re.search(r"<!\[CDATA\[(.*?)\]\]>", resp.text, re.DOTALL)
        if not m:
            return []
        html = m.group(1)

        # 无评分记录
        if "alert_error" in html or "没有评分" in html:
            return []

        soup = BeautifulSoup(html, "html.parser")
        items = soup.select("ul.post_box > li.flex-box")
        rates: list[Rating] = []
        i = 0
        while i < len(items):
            divs = items[i].find_all("div")
            if len(divs) < 3:
                i += 1
                continue

            # 不含数字的是表头行，跳过
            score_text = divs[0].get_text(strip=True)
            sm = re.search(r"([+-]?\d+)", score_text)
            if not sm:
                i += 1
                continue

            # 检查下一行是否是理由（只有1个div）
            reason = ""
            if i + 1 < len(items):
                next_divs = items[i + 1].find_all("div")
                if len(next_divs) == 1:
                    reason = next_divs[0].get_text(strip=True)
                    i += 1  # 跳过理由行

            rates.append(Rating(
                score=int(sm.group(1)),
                user=divs[1].get_text(strip=True),
                time=divs[2].get_text(strip=True),
                reason=reason,
            ))
            i += 1

        return rates

    # ── Reply to thread ───────────────────────────────────────────────

    def reply(self, tid: str, message: str) -> dict[str, Any]:
        """Post a reply to a thread. Requires login."""
        if not self._logged_in or not self._formhash:
            raise S1Error("Login required to reply")

        self._rate_limit()
        url = f"{self.api_url}/index.php?module=sendreply&replysubmit=yes"
        data = {
            "formhash": self._formhash,
            "tid": tid,
            "message": message,
        }
        resp = self.session.post(url, data=data)
        resp.raise_for_status()
        body = _parse_json(resp.text)

        error = body.get("error")
        if error:
            raise S1Error(f"Reply failed: {error}")

        return body

    # ── Raw request (for extensibility) ───────────────────────────────

    def raw_get(self, path: str, params: Optional[dict[str, str]] = None) -> dict[str, Any]:
        """Make a raw GET request to the API and return parsed JSON."""
        self._rate_limit()
        url = f"{self.api_url}/{path.lstrip('/')}"
        resp = self.session.get(url, params=params or {})
        resp.raise_for_status()
        return _parse_json(resp.text)

    def raw_post(self, path: str, data: dict[str, str]) -> dict[str, Any]:
        """Make a raw POST request to the API and return parsed JSON."""
        self._rate_limit()
        url = f"{self.api_url}/{path.lstrip('/')}"
        resp = self.session.post(url, data=data)
        resp.raise_for_status()
        return _parse_json(resp.text)


# ── Helpers ─────────────────────────────────────────────────────────────


def _parse_json(text: str) -> dict[str, Any]:
    """Parse the API JSON response, handling potential charset issues."""
    import re

    # The API sometimes returns JSON wrapped in CDATA or with leading whitespace
    text = text.strip()
    if text.startswith("//"):
        # Some Discuz! responses start with // CDATA
        text = text[2:].strip()

    try:
        return requests.models.complexjson.loads(text)
    except ValueError:
        # Try to extract JSON object
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            return requests.models.complexjson.loads(match.group())
        raise


def format_timestamp(ts: int) -> str:
    """Format a Unix timestamp to a readable date string."""
    if ts == 0:
        return "unknown"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
