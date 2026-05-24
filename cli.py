"""
S1 Forum CLI
=============
Command-line interface for browsing the S1 forum.

Usage:
    python -m s1_client login <username> <password>
    python -m s1_client forums
    python -m s1_client threads <fid> [--page N] [--type TYPE_ID]
    python -m s1_client posts <tid> [--page N] [--last N]
    python -m s1_client reply <tid> "<message>"   # requires login
    python -m s1_client query "<natural language query>"
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import requests
from typing import Any

from .client import (
    S1Client,
    S1Error,
    PageInfo,
    Thread,
    format_timestamp,
)


def cmd_login(client: S1Client, args: argparse.Namespace) -> None:
    """Log in and save session."""
    body = client.login(args.username, args.password)
    msg_val = body.get("Message", {}).get("messageval", "")
    print(f"Logged in as: {client.username} (uid={client.uid})")
    print(f"formhash: {client.formhash}")
    print(f"Message: {msg_val}")


def cmd_forums(client: S1Client, args: argparse.Namespace) -> None:
    """List all forum categories and forums."""
    categories = client.get_forum_groups()

    if args.json:
        data = [
            {
                "category": cat.name,
                "forums": [
                    {
                        "fid": f.fid,
                        "name": f.name,
                        "threads": f.threads,
                        "today_posts": f.today_posts,
                    }
                    for f in cat.forums
                ],
            }
            for cat in categories
        ]
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    for cat in categories:
        print(f"\n{'=' * 60}")
        print(f"  {cat.name}")
        print(f"{'=' * 60}")
        for f in cat.forums:
            # Add indent for readability
            print(f"  [{f.fid:>4}] {f.name}")
            print(f"        threads={f.threads}, today={f.today_posts}")


def cmd_threads(client: S1Client, args: argparse.Namespace) -> None:
    """List threads in a forum."""
    threads, page_info, thread_types = client.get_threads(
        fid=args.fid, page=args.page, type_id=args.type
    )

    if args.json:
        data = {
            "page": {
                "current": page_info.page,
                "total": page_info.total,
                "has_next": page_info.has_next,
            },
            "thread_types": [
                {"type_id": t.type_id, "type_name": t.type_name}
                for t in thread_types
            ],
            "threads": [
                {
                    "tid": t.tid,
                    "title": t.title,
                    "author": t.author,
                    "author_id": t.author_id,
                    "replies": t.replies,
                    "type_name": t.type_name,
                }
                for t in threads
            ],
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    # Print thread type filter info
    if thread_types:
        print("\nThread types:")
        for tt in thread_types:
            print(f"  [{tt.type_id}] {tt.type_name}")

    print(f"\nThreads (page {page_info.page}/{page_info.total}):")
    print(f"{'─' * 70}")
    for t in threads:
        hide_mark = " [HIDDEN]" if t.is_hide else ""
        type_str = f" [{t.type_name}]" if t.type_name else ""
        print(f"  #{t.tid:<6} {t.title[:50]}{type_str}")
        print(f"          by {t.author}  replies={t.replies}{hide_mark}")
    print(f"\nPage {page_info.page}/{page_info.total}")


   
def _convert_reply_quotes(text: str) -> str:
    """将Discuz回复引用转换为带"> "前缀的格式."""
    import re

    # 处理 <div class="reply_wrap"> 格式的引用
    def replace_reply_wrap(match):
        # 提取引用头和引用内容
        full_quote = match.group(1)
        
        # 提取用户名和时间
        author_match = re.search(r'<font color="#999999">([^<]+) 发表于 ([^<]+)</font>', full_quote)
        if author_match:
            author = author_match.group(1).strip()
            timestamp = author_match.group(2).strip()
        else:
            author = "未知"
            timestamp = "未知时间"
        
        # 提取引用正文（去掉开头的链接和作者信息）
        content_match = re.search(r'</a><br />\r\n(.*?)$', full_quote, re.DOTALL)
        if content_match:
            content = content_match.group(1).strip()
        else:
            content = ""
        
        # 清理 HTML 标签
        content = re.sub(r'<[^>]+>', '', content)
        content = content.replace('&amp;', '&')
        
        # 每行加上 "> "
        quoted_lines = [f"> {line}" for line in content.split('\n') if line.strip()]
        
        return f"\n[引用] {author} 发表于 {timestamp}\n" + "\n".join(quoted_lines) + "\n"
    
    # 匹配 reply_wrap 块
    pattern = r'<div class="reply_wrap">(.*?)</div>'
    text = re.sub(pattern, replace_reply_wrap, text, flags=re.DOTALL)
    
    # 清理剩余的 HTML 标签
    text = re.sub(r'<br\s*/?>', '\n', text)
    text = re.sub(r'<[^>]+>', '', text)
    
    # 清理多余空行（但保留一个空行分隔引用和回复）
    text = re.sub(r'\n{3,}', '\n\n', text)
    
    # 处理 HTML 实体
    text = text.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    text = text.replace('&quot;', '"').replace('&#39;', "'")
    text = text.replace('&nbsp;', ' ')
    
    return text.strip()

def cmd_posts(client: S1Client, args: argparse.Namespace) -> None:
    """View posts in a thread."""
    if args.last > 0:
        # Fetch last N pages: first get page 1 to know total pages
        first_posts, first_page_info, thread_info = client.get_posts(tid=args.tid, page=1)
        total_pages = first_page_info.total
        start_page = max(1, total_pages - args.last + 1)

        all_posts = []
        for p in range(start_page, total_pages + 1):
            batch, _, _ = client.get_posts(tid=args.tid, page=p)
            all_posts.extend(batch)

        # Use the last page's page_info for display
        posts, page_info = all_posts, PageInfo(page=start_page, total=total_pages, has_next=False)
    else:
        posts, page_info, thread_info = client.get_posts(tid=args.tid, page=args.page)


    # Fetch ratings if --rate is set
    if args.rate:
        for p in posts:
            if p.is_first:
                continue  # skip OP post, rarely rated
            p.rates = client.get_rates(tid=args.tid, pid=str(p.pid))


    if args.json:
        data = {
            "page": {
                "current": page_info.page,
                "total": page_info.total,
                "has_next": page_info.has_next,
            },
            "thread": {
                "tid": thread_info.tid,
                "title": thread_info.title,
                "author": thread_info.author,
            }
            if thread_info
            else None,
            "posts": [
                {
                    "pid": p.pid,
                    "author": p.author,
                    "author_id": p.author_id,
                    "number": p.number,
                    "is_first": p.is_first,
                    "is_op": p.is_op,
                    "datetime": p.datetime,
                    "datetime_str": format_timestamp(p.datetime),
                    "message": p.message,
                }
                for p in posts
            ],
        }

        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    # 统一使用 NGA 风格输出
    if thread_info:
        print(f"\n# {thread_info.title}")
        print(f"tid={thread_info.tid} | Page {page_info.page}/{page_info.total} | {thread_info.replies} replies")
        print()

    for p in posts:
        tags = []
        if p.is_first:
            tags.append("LZ")
        if p.is_op:
            tags.append("OP")
        tag_str = f" [{', '.join(tags)}]" if tags else ""

        print(f"## #{p.number}{tag_str} {p.author}")
        print(f"pid={p.pid} | {format_timestamp(p.datetime)}")
        print()

        content = _convert_reply_quotes(p.message)
        content = _strip_html(content)

        if content:
            print(content)
        else:
            print("*(no content)*")

        # Show ratings
        if hasattr(p, 'rates') and p.rates:
            for r in p.rates:
                print(f"  [{r.score:+d}] {r.user} ({r.reason})")
        print()
    print(f"--- Page {page_info.page}/{page_info.total} ---")


def cmd_reply(client: S1Client, args: argparse.Namespace) -> None:
    """Reply to a thread."""
    if not client.is_logged_in:
        print("Error: You must log in first. Use 'login' command.", file=sys.stderr)
        sys.exit(1)
    body = client.reply(args.tid, args.message)
    msg = body.get("Message", {}).get("messagestr", "Reply posted.")
    print(f"Reply posted: {msg}")


def cmd_query(client: S1Client, args: argparse.Namespace) -> None:
    """Natural language query interface for AI use.

    Accepts queries like:
    - "list forums"
    - "show threads in forum 4"
    - "view thread 1234567 page 2"
    - "show posts by user 123456 in thread 789"
    """
    query = args.query.lower().strip()

    # Set defaults for sub-command attributes
    if not hasattr(args, "page"):
        args.page = 1
    if not hasattr(args, "type"):
        args.type = None
    if not hasattr(args, "tid"):
        args.tid = None
    if not hasattr(args, "fid"):
        args.fid = None
    if not hasattr(args, "message"):
        args.message = None

    # Parse query patterns
    if query in ("list forums", "show forums", "forums"):
        cmd_forums(client, args)
        return

    # thread/topic patterns
    import re

    # "view thread <tid>" or "posts in thread <tid>"
    if re.search(r"\bview\s+thread\b", query) or re.search(r"\bposts?\s+in\s+thread\b", query):
        m = re.search(r"thread[\s:=#]*(\d+)", query)
        if m:
            args.tid = m.group(1)
            pm = re.search(r"page[\s:=]*(\d+)", query)
            args.page = int(pm.group(1)) if pm else 1
            lm = re.search(r"last[\s:=]*(\d+)", query)
            args.last = int(lm.group(1)) if lm else 0
            cmd_posts(client, args)
            return

    # standalone "thread <tid>"
    m = re.match(r"thread[\s:=#]*(\d+)", query)
    if m:
        args.tid = m.group(1)
        pm = re.search(r"page[\s:=]*(\d+)", query)
        args.page = int(pm.group(1)) if pm else 1
        lm = re.search(r"last[\s:=]*(\d+)", query)
        args.last = int(lm.group(1)) if lm else 0
        cmd_posts(client, args)
        return

    # "threads in forum <fid>" or "show threads <fid>"
    m = re.search(r"\b(?:threads|topics)\s+(?:in\s+)?(?:forum\s+)?(?:fid[\s:=]*)?(\d+)", query)
    if m:
        args.fid = m.group(1)
        pm = re.search(r"page[\s:=]*(\d+)", query)
        args.page = int(pm.group(1)) if pm else 1
        cmd_threads(client, args)
        return

    # unknown query
    print("I understand these queries:")
    print("  'list forums'                     - show all forum categories")
    print("  'threads in forum <fid>'          - list threads in a forum")
    print("  'threads in forum <fid> page <N>' - list threads with pagination")
    print("  'view thread <tid>'                - view posts in a thread")
    print("  'view thread <tid> page <N>'       - view posts with pagination")
    print("  'login <user> <pass>'              - log in")


def _strip_html(text: str) -> str:
    """Remove HTML tags and unescape common entities."""
    import re

    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&quot;", '"').replace("&#39;", "'")
    text = text.replace("&nbsp;", " ")
    return text.strip()


def _html_to_markdown(text: str) -> str:
    """Convert HTML content to Markdown for AI-friendly reading."""
    import re

    # Preserve images
    text = re.sub(r'<img[^>]*src=[\'"](\S+?)[\'"][^>]*>', r'![](\1)', text)

    # Preserve links: <a href="url">text</a> -> [text](url)
    text = re.sub(
        r'<a[^>]*href=[\'"](\S+?)[\'"][^>]*>(.*?)</a>',
        r'[\2](\1)',
        text,
        flags=re.DOTALL,
    )

    # Bold/strong
    text = re.sub(r'<(?:b|strong)>(.*?)</(?:b|strong)>', r'**\1**', text, flags=re.DOTALL)
    # Italic
    text = re.sub(r'<(?:i|em)>(.*?)</(?:i|em)>', r'*\1*', text, flags=re.DOTALL)
    # Underline -> not in markdown, use emphasis
    text = re.sub(r'<(?:u|span)>(.*?)</(?:u|span)>', r'\1', text, flags=re.DOTALL)

    # Blockquote
    def _blockquote(m: re.Match) -> str:
        content = m.group(1).strip()
        lines = content.split("\n")
        return "\n".join(f"> {l}" for l in lines)

    text = re.sub(r'<blockquote>(.*?)</blockquote>', _blockquote, text, flags=re.DOTALL)

    # Block-level tags -> double newline
    text = re.sub(r'</?(?:div|p|header|section|footer|pre)[^>]*>', "\n\n", text)
    # <br> -> newline
    text = re.sub(r"<br\s*/?>", "\n", text)

    # Lists (basic)
    text = re.sub(r"<li>(.*?)</li>", r"- \1", text, flags=re.DOTALL)
    text = re.sub(r"</?[ou]l[^>]*>", "\n", text)

    # Delete any remaining HTML tags
    text = re.sub(r"<[^>]+>", "", text)

    # Unescape HTML entities
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&quot;", '"').replace("&#39;", "'")
    text = text.replace("&nbsp;", " ")

    # Collapse excessive blank lines (max 2)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def _shared_parent() -> argparse.ArgumentParser:
    """Parent parser with shared flags for all subcommands."""
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--json", action="store_true", help="Output in JSON format")
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="S1 Forum CLI - browse saraba1st.com from the terminal",
    )
    parser.add_argument("--json", action="store_true", help="Output in JSON format")

    sub = parser.add_subparsers(dest="command", help="Available commands")
    parent = _shared_parent()

    # login
    p_login = sub.add_parser("login", parents=[parent], help="Log in to the forum")
    p_login.add_argument("username", help="Username")
    p_login.add_argument("password", help="Password")

    # forums
    sub.add_parser("forums", parents=[parent], help="List all forum categories and forums")

    # threads
    p_threads = sub.add_parser("threads", parents=[parent], help="List threads in a forum")
    p_threads.add_argument("fid", help="Forum ID")
    p_threads.add_argument("--page", type=int, default=1, help="Page number")
    p_threads.add_argument("--type", help="Thread type ID filter")

    # posts
    p_posts = sub.add_parser("posts", parents=[parent], help="View posts in a thread")
    p_posts.add_argument("tid", help="Thread ID")
    p_posts.add_argument("--page", type=int, default=1, help="Page number")
    p_posts.add_argument("--last", type=int, default=0, help="Fetch last N pages (supercedes --page)")
    p_posts.add_argument("--rate", action="store_true", help="Show ratings for each post")

    # reply
    p_reply = sub.add_parser("reply", parents=[parent], help="Reply to a thread (requires login)")
    p_reply.add_argument("tid", help="Thread ID")
    p_reply.add_argument("message", help="Reply message")

    # query
    p_query = sub.add_parser("query", parents=[parent], help="Natural language query for AI use")
    p_query.add_argument("query", help='e.g. "list forums", "threads in forum 4", "view thread 1234567"')

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        sys.exit(1)

    client = S1Client()
    # Load session from --session or env if implemented

    try:
        if args.command == "login":
            cmd_login(client, args)
        elif args.command == "forums":
            cmd_forums(client, args)
        elif args.command == "threads":
            cmd_threads(client, args)
        elif args.command == "posts":
            cmd_posts(client, args)
        elif args.command == "reply":
            cmd_reply(client, args)
        elif args.command == "query":
            cmd_query(client, args)
    except S1Error as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except requests.exceptions.RequestException as e:
        print(f"Network error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
